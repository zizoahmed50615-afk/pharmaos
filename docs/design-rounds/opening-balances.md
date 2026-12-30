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
