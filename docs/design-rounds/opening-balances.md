# Opening balances (5.14) - eight rounds

Screen: `apps/web/src/app/(app)/inventory/opening/page.tsx`. Commit `a274bcf` on
`part5-opening-balances-five-sides`, on top of `ac073c5` (main).

**Evidence status, said first because a round is a claim.** Every round below is a code and copy
review against the API contract in `opening_balance_service._side_state` and the fixture in
`apps/web/harness/entry.tsx`. **No frames were captured and no independent judge scored this
screen**: the environment this lane ran in cannot build the web app (no `node_modules`, and the
harness needs a production build plus a real API and database). So the layout claims in rounds 5-7
are reasoned from the classes and the flex-wrap behaviour, not measured at 1440 and 390, and the
charter's ≥9-from-every-independent-judge bar is **not met - it is unmet, not waived**. The frames
and the council are owed by whoever runs this on a machine that can build.

## R1 - the label that turned three facts into one

Found: `page.tsx:231` was `side.side === 'customer' ? t('opening.side_customer') : t('opening.side_supplier')`.
The API has returned five sides since `20261230000900` widened the side constraint, so the cash in
the safe, the stock on the shelves and the capital each rendered under the heading "حساب الموردين"
with the supplier's state copy. A pharmacy reading its own screen would have read its capital as a
payable.

Changed: five headings in a switch of literals (`OpeningSideHeading`), so the i18n gate can see
every one of them and no template can print a key.

## R2 - what each side is, before what state it is in

Found: the card said only the state ("مسوّدة، لسه ما اتعتمدتش") and never what the side was for.
Five sides in two families needed the sentence that makes them the same kind of fact or different
kinds: a party side posts to that party's ledger; an operational side is the branch's own figure.

Changed: two sections (حساب العملاء والموردين / أرقام الفرع) each with a one-line description, and a
`sideDetailKey` sentence per side. The section header is not decoration: it is what stops a reader
adding a customer balance to the capital figure.

## R3 - the words a state may not borrow

Found: `opening.state_approved_headline` says "معتمد ومحسوب" (approved and counted) and
`opening.posted_rows` prints "عدد القيود". Neither is true of an operational side: approving cash
posts no ledger entry (there is no cash account until 11.3/11.9), and the service's `posted_rows`
of 1 there means "the approved row IS the fact", not "one entry".

Changed: per-family state copy. Operational approved reads "مسجَّل ومعتمد" with a detail that says
it posts nothing and its entries are 11.9; `postedLabelKey` becomes "الرقم المسجَّل"; and
`showsPostedRows` is false, so the card never prints an entry count for a side that has none.

Also found and fixed in the same round: an operational **draft** has `posted_total` `0.00` because
nothing is recorded, so printing it would be the zero-balance lie this module exists to prevent. An
operational draft now shows the claim and no recorded figure.

## R4 - the comparison the plan's done-when needs

Found: the service computes the shelves at batch cost (`_STOCK_AT_COST_SQL`) and the difference
from the recorded figure, and the screen dropped both fields. Without them the plan's "the recorded
figures match the operational balances" is a figure compared with itself.

Changed: the stock card prints `opening.stock_at_cost`, `opening.stock_difference`, and either
`opening.stock_matches` or `opening.stock_mismatch`. The fixture carries real arithmetic, not
decoration: 45000.00 recorded, 44650.00 at cost, 350.00 difference, so the mismatch sentence is the
one a frame would show.

Zero is tested as a decimal string (`isZeroAmount`), not by parsing it into money: the amount the
API sends is the amount the screen prints, and a second arithmetic on the one number is the defect
the money gates exist for.

## R5 - what has no comparison

Found: `operational_total` is null for cash and capital by design, "so a reader never mistakes 'not
computable' for 'matches'". A card that silently omits the block reads as agreement by omission.

Changed: cash and capital each say there is no operational figure to compare against, and capital's
sentence carries the identity it is checked against at approval (cash + stock + customers -
suppliers, `_capital_from_operational_sides`). The screen does not compute it: that would be a
second arithmetic, and the API already refuses an approval that disagrees.

## R6 - the fields the card dropped

Found: the API sends `switch_date`, `note`, `version` and `currency_code`; the client type carried
none of the four and the card printed none of the first two. A reader could not see the day the
figures belong to, which is the one date an opening balance means.

Changed: the type carries all four, and the card prints the switch date and the note when present.
`version` and `currency_code` are carried but not printed: a version is a diff's business, and the
branch's currency is already the one every amount on the page is formatted in.

## R7 - 1440 and 390

Reasoned, not measured: the page keeps `max-w-6xl` and its existing `flex-wrap` header; each row of
the card is `flex flex-wrap items-center justify-between gap-3`, so a 390 viewport wraps the heading
and badge onto separate lines rather than shrinking either; the comparison block is a bordered
`space-y-1` stack with each figure on its own row, which is the shape that survives 390 without a
horizontal scroll; the two sections are `space-y-8` apart so the families separate at both widths.

**Owed:** the frames. Until they exist, this round is a design intention with a class list behind
it, and the target-size, overflow and below-fold gates have not seen the new card.

## R8 - the record

Changed: `lib/opening-balance.test.ts` grows from 9 to 16 cases - the five side sentences are
distinct, an approved operational figure uses the recorded copy and no entry count, an approved
party balance keeps the ledger words, an operational draft prints no recorded figure, a locked
operational figure says what locked it, and `isZeroAmount` reads the string without parsing it.

Also: the harness fixture now answers five sides in four states (draft with the approve button,
approved party with the reverse button, nothing recorded, approved stock with a real mismatch,
approved capital), so the existing `?page=opening` capture at 1440 and 390 renders the screen this
lane is about instead of a two-side answer that could never disagree.

And the plan's own evidence line is corrected: row 5.14 cited `20261230000300`, a number that
exists nowhere in the repository; the migration that does the work is `20261230000900`.

**Still owed, in order:** frames at 1440 and 390 (light), the council's scores, and the gates that
need a build (`check:target-size`, `check:overflow`, `check:below-fold`, `check:contrast-rendered`).

## Round 2 - the three judges' union (30 Dec, after the first real frames)

Three independent judges scored the two real frames (production build, real Postgres) at 6, 7 and
7.0 overall, none of them at 9. Their findings, the union of what they could show in the frames,
and what this round did with each. The frames were re-taken by the release lane, not here: this
environment still cannot build the app.

| #   | finding                                                                                                                                                                                                             | done                                                                                                                                                                                                                                                                                                             |
| --- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | the capital card printed the draft sentence written for a party balance ("does not enter the capital figure") ON the capital figure, and carried a claim label ("المبلغ المطالب به") although nobody claims capital | capital gets its own label and its own draft sentence; the sentence no longer denies the number it sits under                                                                                                                                                                                                    |
| 2   | the screen could not enter or correct a figure at all (`saveOpeningDraft` had zero callers), so a pharmacy with no cutover file had no path to state cash, stock or capital                                         | an inline entry form on the three operational sides, gated on `inventory.adjust`, with the switch date and a note; the party section says in words that its balances come from the cutover file, one line per party                                                                                              |
| 3   | plan numbers printed in the product: "قيوده في 11.9" in three strings                                                                                                                                               | removed from all three; the sentences say "operational data, not a ledger entry" in words                                                                                                                                                                                                                        |
| 4   | no summary and no order: five equal cards, 2,450px at 1440, capital last                                                                                                                                            | a five-figure summary at the top with capital as the total row and the identity stated once; each card's figure above its prose; the action beside the figure it acts on                                                                                                                                         |
| 5   | at 390 the comparison panel put label and value ~300px apart                                                                                                                                                        | stacked below the `sm` breakpoint, a facing row above it                                                                                                                                                                                                                                                         |
| 6   | voice: the header badge was Egyptian colloquial while the cards are MSA, and the approval line said "اليوم 7:23 م" inside a permanent record                                                                        | badge in MSA; the approval time is absolute (DD/MM/YYYY HH:MM)                                                                                                                                                                                                                                                   |
| 7   | currency position flipped inside one card ("ج.م 24,850.00" above "0.00 ج.م")                                                                                                                                        | every money value on the screen is an isolated LTR run, so the symbol sits in one place at every position                                                                                                                                                                                                        |
| 8   | an approved balance read quieter than a draft (neutral outline vs amber)                                                                                                                                            | the chip's tone follows the state: draft amber, approved green, locked/predates blue, none/reversed neutral                                                                                                                                                                                                      |
| 9   | the capital formula broke mid-expression at 390 with a dangling operator                                                                                                                                            | the formula is a sentence now (no operators to dangle), and it is stated once - the card's description - with the draft sentence pointing at it instead of repeating it                                                                                                                                          |
| 10  | the switch date was repeated in all five cards                                                                                                                                                                      | stated once, in the summary header                                                                                                                                                                                                                                                                               |
| 11  | the self-approval note was styled like the timestamp beside it                                                                                                                                                      | its own warning line, on `bg-warning-soft`                                                                                                                                                                                                                                                                       |
| 12  | body measure ~100 characters at 1440                                                                                                                                                                                | descriptive paragraphs capped at `max-w-prose`                                                                                                                                                                                                                                                                   |
| 13  | chip text measured 4.48:1 at ~12px, just under AA                                                                                                                                                                   | **NOT DONE.** The ratio belongs to `--warning-ink` on `--warning-soft`, which every chip in the product shares; changing it is a token change that has to be measured by `check:contrast-rendered` across the pages, and that needs a build this environment does not have. Recorded here rather than guessed at |
| 14  | four "spelling errors" (بالتلكلفة, مستتي, متاحة المخزون, قابل لرأس المال)                                                                                                                                           | **NOT REAL.** None of the four exists in `i18n.ts`; the judge misread anti-aliased glyphs in a zoomed raster. Nothing changed                                                                                                                                                                                    |

Still owed after this round: fresh frames at 1440 and 390 from the release lane, the same three
judges scoring again, and the contrast item above as its own measured token change.

## Round 3 - the owner's ten (30 Dec 20:15)

The owner read the round-2 frames himself and wrote ten defects. Every one of them is a thing a
reader sees, not a thing a linter sees, and nine of the ten are fixed here. The work is a patch:
this environment cannot build the app, so every line below says what was parsed and formatted, not
what was rendered.

| #   | the finding, in the owner's terms                                                                                                           | what the tree does now                                                                                                                                                                                                                                                                                                                                            |
| --- | ------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | the entry form could not say which side it was entering: one form sat outside the cards and the amount field had no subject                 | the form is inside each operational card, its heading names the side (`تسجيل رقم: النقد`), and the field labels are attached with `htmlFor`/`id` pairs keyed on the side. The capital form carries one extra line saying what the prefilled figure is                                                                                                             |
| 2   | the summary withheld the numbers it summarised: a draft printed no figure, and the row said "not approved" where a reader wanted the number | every row prints its figure - a draft prints its claim, in the warning colour, with the state chip in the next column - under three column headers (البند / الحالة / الرقم). Capital is the total row, and when all four terms are signed the identity is written out with its signs: `+ 18,250.00 + 142,900.00 + 24,850.00 − 61,400.00 = 124,600.00`             |
| 3   | the screen asked for a number it had already computed, then refused it if the person typed another                                          | capital is derived, not typed. The server computes the identity (`_capital_from_operational_sides`) and returns it as the capital side's `operational_total`; the capital card prints it as the comparison, the entry form arrives prefilled with it, and the hint says to change it only when one of the four is still a draft. Nothing on the client adds money |
| 4   | the currency order still flipped between two figures in one card                                                                            | no figure on the page carries a symbol. `formatAmount` prints the bare number and the currency is stated once, in the summary header (`المبالغ بعملة الفرع: ج.م`)                                                                                                                                                                                                 |
| 5   | three date formats on one screen                                                                                                            | one: the switch date is shown once, in the summary header, as `DD/MM/YYYY` through `toDayFirstDisplay`; the approval moment is `DD/MM/YYYY HH:MM` absolute through `formatDateTimeAbsolute`; the input is `DayFirstDateInput`, which takes and returns ISO and shows day-first                                                                                    |
| 6   | the primary action changed place between 1440 and 390                                                                                       | the card's action bar is `ms-auto` inside a `flex-wrap` row whose first item is the figure: the action sits at the inline end at every width, and wraps under the figure rather than moving to the other side of it                                                                                                                                               |
| 7   | the destructive control was the loudest thing on the card                                                                                   | `reverse` is `variant="outline"`; the danger tone stays where the decision is made, in the confirmation dialog                                                                                                                                                                                                                                                    |
| 8   | money did not align on the decimal                                                                                                          | every figure is `tabular-nums` in a `text-end` run of fixed width (`w-32` in the summary and the comparison, `w-24` for the state column), so the decimals line up down the column                                                                                                                                                                                |
| 9   | the self-approval warning had surface but no weight                                                                                         | `text-sm font-medium` on `bg-warning-soft`, a paragraph of its own, not a footnote under the timestamp                                                                                                                                                                                                                                                            |
| 10  | section headers and card titles were within a pixel of each other                                                                           | the two levels are two steps apart: section headings `text-xl`, card titles `text-base`. The intro and every descriptive paragraph are `max-w-prose`, which is ~150 characters at this measure rather than the ~230 the intro ran at                                                                                                                              |

**One thing the owner did not ask for, and why it is here.** The capital comparison needed a
decision the round-2 tree never made: a sum built from approved rows only is a _partial_ sum while
one of the four sides is still unapproved, and printing a difference against it says the recorded
figure disagrees when the arithmetic is merely unfinished. The service now reports the partial
figure (the entry form needs it) and reports `difference` only when all four sides have a signed
row - the same condition approval refuses on. The card says "not counted yet, approve the four
first" instead of a verdict. It also fixes a sentence that was already wrong in round 2: a side
with nothing recorded printed "the recorded figure matches", because a null difference was read as
zero. A verdict now needs a difference to have been reported at all.

**A frame that did not exist.** The resting fixture leaves cash unrecorded, which is the frame that
shows the entry form - and it is therefore the one frame that cannot print the capital identity.
`?query=counted` (the variant axis a state can already name) answers all five sides approved with
the owner's own figures, and `InvOpeningCounted` declares it in `harness/states/inventory.mjs`. Its
assertion reads structure, not copy: five amounts on the identity line, the minus sign, the equals
sign, and a capital total row printing the figure the line ends on. This is the first state the
`opening` page has ever had, so `state-pages.ratchet.json` falls from 10 to 9.

**Also in this patch, because the gates ask for it in the same commit:** `date-render.ratchet.json`
falls from 2 to 1 (the last raw date render on this screen is gone, and a ratchet may only fall),
and `opening.comparison_capital` / `opening.figure_unapproved` are deleted from both dictionaries
now that nothing reads them. The opening screen's copy stays MSA, so the copy ratchet - which
records colloquial strings per key - gains nothing for it.

**Red chunk 134, and the rule behind it.** The sweep found the screen telling a pharmacist that a
signed figure was invalid because a background job ran. `_OPERATIONAL_LATER_SQL` counted every
`stock_movements` row created after approval with no quantity filter, so the expiry sweep's
`quantity_delta = 0` row - the row that records the sellable stock changing while the physical
quantity does not - flipped an approved stock balance to `locked`. The count now excludes a zero
delta, and the same filter applies to a zero-amount cash movement and to the capital count that sums
the two: a movement that moves nothing is not the branch moving on the account. The test that caught
it stays as written, because it is asserting that decision. Its sibling test also had a fixture
defect of its own - it wrote `movement_type="sale"`, which `chk_movement_type` has never allowed;
the value is `sale_out`.

**Not done, and named rather than hidden:**

- the chip's text contrast (round 2, item 13) is still 4.48:1. It is a shared token
  (`--warning-ink` on `--warning-soft`) and the change has to be measured by
  `check:contrast-rendered` across every page that uses a warning chip, which needs a build. It
  stays open as its own token commit.
- frames at 1440 and 390 for the new state, and the judges' scores, are the release lane's to take:
  `check:target-size`, `check:overflow`, `check:below-fold` and `check:contrast-rendered` all need a
  rendered build, and this environment has none.

## Round 4 - the two judges' union (30 Dec, judges 1-3: 7, 7.5, 7)

Round 3 did not pass. Judge 3 found a money defect rather than a polish one and judge 2 found the
same defect from the other direction, which is what settled it.

**The defect: the page stated two rules for its central figure.** The summary footnote said capital
is computed from approved figures only; the capital card computed 124,600.00, which includes the two
drafts (customers 24,850.00 and suppliers 61,400.00). Approved-only would have been 161,150.00. The
number being offered for approval followed one rule while the rule printed above it said another.

The decision, taken by the owner and applied here: the printed rule wins. The card presents no
approvable figure until all four sides are signed; until then it names the sides it is waiting for
and says the figure appears when they are approved. The prefilled override field is gone - a derived
total is not hand-edited - and so is the subtitle that told a person to edit the computed number
"only while something is unapproved", which was the second half of the same contradiction. Showing
161,150.00 instead was considered and rejected: it drops a 61,400.00 supplier liability out of
capital, and an overstated capital figure is the kind that gets signed.

When the four are signed the card shows the sum and offers one action, `record the derived figure
and approve it`: two calls, no typing, and the service still refuses a capital draft that disagrees
with the identity. A failed approval leaves the draft visible rather than hiding it.

| #   | finding (judge)                                                                                                          | what the tree does now                                                                                                                                                               |
| --- | ------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 1   | capital copy tells two stories, and the card offers a figure built on drafts (2, 3)                                      | the rule above: no figure, no difference, no form, no approve until the four are signed; the drafts are named on the card                                                            |
| 2   | the amount input reads `124600.00` while the band above reads `124,600.00` (3)                                           | the capital field is gone with the form; a draft's amount in the cash and stock fields now arrives formatted the way the page prints it, and separators are stripped again on submit |
| 3   | the form title carries a colon, so it reads as a label and a value (3)                                                   | the heading is the side's name and `record a figure` is a muted line under it, not a `title: value` pair                                                                             |
| 4   | the «الرقم» header sits 106px off the values it labels (3)                                                               | the header and the rows share one grid template; a grid cannot disagree with itself the way three flex children can                                                                  |
| 5   | the save button is indented 13px from every other primary (3)                                                            | the form's bordered box is gone (it was the 12px padding plus 1px border); the form is separated by a rule and its button sits on the card's own inline edge                         |
| 6   | at 390 the item name gets the narrowest column and breaks over three lines while the amount column holds 60px unused (3) | on a phone the row is two columns - name and amount at their natural widths - and the state chip moves under the name; the fixed 6rem/8rem columns return at `sm`                    |
| 7   | the amount field has no currency at it; the unit is 2,300px above (3)                                                    | the field's label carries it: `المبلغ (ج.م)`                                                                                                                                         |
| 8   | the self-approval warning is styled as a footnote (3)                                                                    | a marked block: warning surface, a 4px warning rule down its inline start, body size, medium weight                                                                                  |
| 9   | `save draft` and `approve` are both filled primary with opposite meanings (3)                                            | the draft save is an outline button; approval keeps the primary weight                                                                                                               |
| 10  | the same figure is presented three ways across sibling cards; the number should be the largest thing on its card (3)     | one `Amount` at hero size per card, fed by the same `openingSummaryFigure` the summary uses, whatever the state - a claim is the hero figure in warning ink with its label above it  |
| 11  | at 390 the action comes before the text that explains it, at 1440 after (2)                                              | one action bar at the end of the card at every width: figure, explanation, record lines, then the actions                                                                            |
| 12  | the capital card nests a second bordered card inside itself (2)                                                          | the comparison block is a rule and a grid, not a box                                                                                                                                 |
| 13  | in the field row the amount is right-aligned and the date left-aligned (2)                                               | both align to the right: the amount at its field's inline start, the date with `text-end` inside its LTR island                                                                      |
| 14  | the empty note field has no placeholder while its neighbours are filled (2)                                              | `اختياري`                                                                                                                                                                            |
| 15  | two line-height rhythms on one page (2)                                                                                  | one body rhythm: `text-sm leading-6` on the intro and every card paragraph                                                                                                           |
| 16  | the capital card is better composed at 390 than at 1440, so the desktop rail is a flex artifact (3)                      | the figure/action row that stretched a short number across 1,100px is gone; the figure has its own row and the actions their own bar                                                 |

**Not done, and why:**

- judge 2 could not verify focus, hover, error, confirmation or dark-theme states, and asked for
  them to be shot. I cannot render, so nothing here is a frame; the release lane shoots. The
  confirmation on «عكس الرصيد» is reachable in the harness by clicking the reverse control, and the
  error and dark states are the sweep's own arms - they need a shooting pass, not a code change.
- the warning chip's 4.48:1 text contrast is still a shared-token change (round 2, item 13).
