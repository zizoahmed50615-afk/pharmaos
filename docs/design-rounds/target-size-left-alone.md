# Target size: what this gate leaves alone, and why

Written 2026-12-20, to travel with `harness/target-size.baseline.json`. The baseline is a ratchet: it may only go
down. A reader who finds a control in the tree that the gate does not count has to be able to tell a decision from
an omission, so every one is named here with its reason beside it.

**Every number in the baseline is one population.** Presses under the floor, labels whose field carries the press,
controls clipped by a viewport edge, controls reachable only by scrolling, and controls inside a closed disclosure
are five different facts and five different fields. If a number could be two of them, it is two fields.

## The floors, and which arm carries which

| arm       | pointer        | floor | how it is produced                                                                       |
| --------- | -------------- | ----- | ---------------------------------------------------------------------------------------- |
| `default` | fine (a mouse) | 36    | Chrome launched with `--blink-settings=primaryPointerType=4,availablePointerTypes=4,...` |
| `coarse`  | a finger       | 44    | touch emulation, verified per row                                                        |

The fine arm did not exist until 2026-12-20. Headless Chrome reports `pointer: none`, so the default arm matched
neither pointer rule, fell to a floor of 32 that no product rule ever chose, and the gate printed
"pointer rule in effect: NONE". **The 36 floor had never been enforced anywhere in this product.** The first run
with a real pointer found a 620x22 control on the home screen within a minute.

The hybrid till - a mouse and a touchscreen on one machine - matches `pointer: fine` AND `any-pointer: coarse`, so
its floor is 44, not 36. The `precise` variant is written as
`(pointer: fine) and (not (any-pointer: coarse))` for exactly that reason, and this Chrome cannot emulate the
hybrid arm; it is covered by the rule's shape plus the coarse arm, not by a measurement.

## Controls left alone

**`apps/web/src/app/(app)/pos/page.tsx:3262`** - `span.inline-flex h-8`, 32px tall, **not a control.** It is a line
item's unit, stated as text. A line with a single packaging level used to render a `select` offering one option; the
span replaced it because a control that promises a dropdown and opens onto one choice is a lie about what the
product can do. Nothing here is a target, so the floor does not apply: the row it sits in is the target, and the
row clears 44.

## Controls that exist but are not on screen in the measured state

A closed `<details>` keeps its children's layout boxes in Chrome 128+ (`content-visibility: hidden`) and paints
none of them. Those controls are neither small nor clipped; they are not rendered. The gate counts them as
`hidden-in-disclosure` and never as passing, because **the open state is a state this gate does not walk.**

Measured on 390 and 768:

| screen    | disclosure    | controls                                                                                                      |
| --------- | ------------- | ------------------------------------------------------------------------------------------------------------- |
| catalogue | «المزيد»      | `select «نطاق التصدير»` 171x44, `a «تصدير ↓»` 238x44, `button «استيراد»` 238x44, `button «إضافة دواء»` 238x44 |
| licence   | «للدعم الفني» | `button «نسخ اسم الملف»` 49x44, `button «نسخ اسم الأداة»` 49x44                                               |

None of these has been measured in any state by any run of this gate. Opening the disclosure is the next arm, and
until it exists these eight are a named gap rather than an accepted size.

## Arms that are named and not running

A state nobody walks is a state nobody measured, so each one is a row here rather than a sentence somewhere else.

| arm                                    | status                  | what it would cover                                                         | why it is not running                                                                                                                                 |
| -------------------------------------- | ----------------------- | --------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| open-disclosure state                  | **not built**           | the eight controls listed above, on catalogue and licence                   | the probe renders the disclosure closed; opening it is a state the gate does not walk                                                                 |
| hybrid pointer (`fine` + `any-coarse`) | **not measurable here** | a till with a mouse and a touchscreen on one machine, where the floor is 44 | this Chrome cannot present both pointers at once; the coarse arm plus the shape of the `precise` variant is the evidence, and it is not a measurement |
| print-emulation sweep                  | **runs elsewhere**      | `receipt`, `rxprint`, `zreport`                                             | `render.mjs` measures them under print media; a page sweep of them finds an empty display                                                             |
| the on-screen Z screen                 | **no harness page**     | the counter report a cashier reads on the display                           | `zreport` renders the printed sheet; the interactive screen has no harness page at all                                                                |

## Coverage gaps this baseline does not close

- **The on-screen Z report has no harness page.** `zreport` renders the counter sheet - a monospace receipt with
  no controls - so it is print-only and measured under print emulation. The interactive Z screen a cashier reads
  on the display is covered by neither a page sweep nor a print sweep. That is a coverage hole, not an accepted
  size.
- **The open-disclosure state is not walked** (see above).
- **Print pages** (`receipt`, `rxprint`, `zreport`) are measured by `render.mjs` under print emulation, not here.
  Every sweep subtracts them and says so; a sweep that walks them finds nothing and reports NOT MEASURED, which
  is what happened on every run until 2026-12-20, when the subtraction turned out to be dead code.

## Pages measured at zero that are not attributed

The first ratchet named 63 controls under the floor across seven pages. Today's measurement is zero presses in
every state this gate walks. Sixteen of the sixty-three were never presses: `compliance` 12 is 3 labels at 144x19
and `zreport` 4 is 1 label at 220x22, each counted across four arms, and the old headline summed labels into the
floor count. Twelve on `inventory` were fixed by the stores lane (`958ba058b`). Twelve on `notifications` were
fixed here, when the «عرض التفاصيل» link went to `inline-flex min-h-11`.

**These three pages are measured at zero and not attributed: `home` (12), `finance` (6), `reports` (5).** Nothing
on them is a label and nothing is under the floor in the states the gate walks, so the controls were either lifted
or no longer render there. Which commit lifted each one has not been established, and this document does not
claim one.

## The shape of most target-size findings

The height is usually in the container, not missing from the control. The home alerts strip carried its height in
its own `py-2.5`, so the link inside it - the whole row's destination - was 22 pixels of a 42-pixel row, and no
class on the link could have fixed it. The fix was to move the height to where the finger goes. A sweep that only
adds `min-h-11` to the control will keep finding the same defect one level up.
