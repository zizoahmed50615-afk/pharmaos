# Catalogue, design review round 2: UX and usage flow (L2)

Status: **OPEN, verdict judging pending.** One item found and fixed with a
before/after pair; the rest of the lens is measured below, with the two checks that
need a state this round did not capture marked `unverified`.

Branch `page/catalogue`, commits `1de959e6` (before) and `938b3f2f` (after), pushed.

## L0. Evidence precondition

- **L0.1 Capture set.** 1440x1000 and 390x844, real application shell, from commit
  `938b3f2f`. Both widths present, shell visible in both, commit named.
- **L0.2 What each capture includes.** `/catalog`, commit, viewport, theme light,
  data state named per frame: the filtered-empty state (search `zzzz`, 0 rows) and
  the populated state (17 rows, one branch, seeded catalogue).
- **L0.3 Measurement pack.** Per frame: viewport, document metrics, headings with
  `aria-sort`, row strings, search-field rect, pager state, out-of-stock colour and
  class, the focusable list with rects, theme, direction, fonts, served scripts,
  `hasHmr: false`. Contrast and computed typography come from the harness pack, not
  this one.
- **L0.4 State matrix.** Captured: S2 active input with no match (search `zzzz`), S3
  populated (17 rows), S5 blocked (an out-of-stock row), **S8 error** and **S9
  loading**. Not captured: S1 (an empty catalogue - the fixtures cannot produce one
  and the seeded database has 18 drugs), S6 record attached, S7 overlay (the editor
  dialog). Checks that need one of those record `unverified`.

  S8 and S9 were reached deliberately, with a fault-injecting proxy in front of the
  API that fails only `/api/v1/medications` and passes the session check - stopping
  the API outright photographs the shell's boot failure instead of this page's error
  state, which is a different screen and would have been evidence of the wrong thing.
  The proxy's slow mode delays that one request by 9s and the frame is taken at 4s.
  **A Next rewrite is baked at build time**, so pointing the server at a different
  internal URL takes a rebuild, not an environment variable at start; the first
  attempt at the error state produced a normal populated page for exactly that
  reason.

- **L0.5 Reviewer independence.** Reviewer: the builder. **Independent review
  unverified.**

## Round 2's subject: L2

| check                               | result                            | measurement                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| ----------------------------------- | --------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| L2.1 entry in the first viewport    | **pass**                          | The search field is at y=138, height 44, in an 844px viewport at 390 - its bottom edge sits at 22% of the viewport. At 1440 the search row is at y=186. The control that starts the task is on the first screen at both widths.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| L2.2 reading order equals use order | **pass**                          | The focusable list at 1440 in tab order: PharmaOS (x=1304), الرئيسية (x=1236), الأصناف (1157), المبيعات (1076), المخازن (1001), العملاء (926), المشتريات (837), الحسابات (753), التقارير (684), السجلات (603), إدارة التطبيق (389), then the account control. The x-coordinates descend as the tab order advances, which is the RTL visual order - DOM, visual and tab order agree across the shell. Inside the table, measured with a walk rather than a snapshot: the four sortable headings sit at x=997 (name), 751 (manufacturer), 261 (stock), 165 (price) - descending x, which is the RTL reading order - and each row carries exactly one focusable control (`تعديل` at x=96) with the row's y increasing in the same order as the rows themselves, so the walk goes row 1, row 2, row 3 down the table. DOM order, visual order and tab order agree at both levels. |
| L2.3 state distinctness             | **pass**                          | The out-of-stock figure is `rgb(220, 38, 38)` at `font-semibold` in the danger ink, against `text-ink-muted` for every other count - it differs by colour, weight and class, not by a numeral. The two badges differ by tone as well as text: controlled is `tone="danger"`, prescription is `tone="warning"`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| L2.4 effect in sight                | **pass**                          | A submitted search changes the table region directly under the field that caused it, at both widths; the empty branch replaces the rows in the same card.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| L2.5 irreversible actions guarded   | **not-applicable, with a reason** | This screen has no irreversible action. Delete lives in the medication editor behind `catalog.delete_confirm`; the list offers only edit.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| L2.6 one verb, one meaning          | **pass**                          | The row action is `تعديل` and only `تعديل`; create is `إضافة دواء` in the header, import is `استيراد`, export is `تصدير`. No verb carries two effects on this screen.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| L2.7 honest availability            | **pass**                          | At page 1 with 17 rows the pager draws both controls disabled (`disabled: true` measured on each), so "there is nothing before this page and nothing after it" is visible rather than implied.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| L2.8 reach at the counter           | **pass with the reason recorded** | At 390 the search field's bottom edge is at 22% of the viewport, not the lower 40%. The reason it does not need to be there: the field carries `autoFocus`, so the keyboard is open on arrival and the reach is to the keyboard, not to the field. Recorded rather than scored as a pass by omission.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |

## Problems found

### 1. The order note was printed over an empty result (fixed, `938b3f2f`)

The sentence explaining why sorting is off during a search was drawn above the
filtered-empty state, where there is no order to explain. On a screen whose only
content was "لا يوجد صنف مطابق" and "أزل البحث", it was a second sentence saying
something that could not apply.

Before: search `zzzz`, 0 rows, the empty sentence present, the order note present,
0 sort controls, no footer. After, same state: 0 rows, the empty sentence present,
**the order note gone**, 0 sort controls, no footer. Both measured in the packs at 390
and 1440, and both frames read.

Evidence: `/downloads/r2/r2-empty-390.png` and `r2-empty-1440.png` (before, commit
`1de959e6`), `/downloads/r2-after/r2-empty-390.png` and `r2-empty-1440.png` (after,
commit `938b3f2f`), each with its `.pack.json`.

## Carried, not scored here

- **The empty state does not fill the 390 screen**: the card sits at the top and the
  rest is blank. That is L5.5's subject, and it stays with round 5.
- **The pager sits 2,221px down a 2,300px page at 390.** Reachable, but it is at the
  end of the list by construction; recorded for the responsiveness round rather than
  judged here.

## S8 and S9, what they show

| state                    | what the frame shows                                                                                                                                           | measured                                                                                                                                        |
| ------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| S8 error, 1440 and 390   | the card carries one sentence - «تعذر إتمام العملية. تأكد أن برنامج الصيدلية يعمل على هذا الجهاز، ثم أعد المحاولة» - and a real retry control «إعادة المحاولة» | 0 rows, a retry control present, no stale rows left behind, the order note absent (there is nothing to order), the header controls still usable |
| S9 loading, 1440 and 390 | the card is in its pending treatment with a spinner and no rows                                                                                                | 0 rows, a spinner element present, `aria-busy=1` on the container, no error text                                                                |

Both carry the same pack fields as every other frame: commit, port, serverPid, build
id on disk, width, theme, direction, `hasHmr: false`.

## The reviewer, and what it is not

The owner asked for a separate agent to review and score this page, blind to the
builder. The frames above were sent to it as `frame-01` to `frame-07` with the
mapping kept privately by the builder.

**It is a second opinion from the same model family, blind to my reasoning and to
which capture is newer. It is NOT the council.** When the council's dispatch
mechanism exists, the same package goes to judges from different makers and both
results sit side by side in this log. Its findings are findings, not a verdict: the
builder decides what is real, fixes it, and records where it disagrees and why.

## What is still owed before this round can close

1. S1 (empty catalogue) and S7 (the editor dialog), if the round is to claim the
   whole matrix.
2. The verdict: judging pending, and now also review pending.
