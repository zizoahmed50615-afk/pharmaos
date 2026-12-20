# /roles: the screen nobody had photographed

**Base** `ba83b0b2` (the union tip), branch `lane/roles` on `zizoahmed50615-afk/pharmaos-platform`.
**One sha, read from the frames themselves** - all 44 PNGs carry `Commit e5bd7984`,
`SourceCommit e5bd798449879acf467f8fce033abe3fd72038b6`, `SourceTree 5280f6a8`, `Build 671f0893`,
`Dirty false`, `RebuiltFromNamedTree true`. One tree, one build, one shoot: eleven states x 1440/390 x
light/dark. This harness does not yet carry the `treeAtShoot` / `commitDiffersFromBuild` fields, so there is
no case to report - every frame's commit is its build's commit. **The earlier pack named a head the frames
were not built from because one state was re-shot after a later commit and the other thirty-five were left
where they were. One tree per shoot is the rule now, and this shoot is one tree.**

**Why this screen.** The design-guards gate derived its page list from the route tree for the first time
tonight and found `/roles` at **32 controls under the target-size floor at 1440** - second-worst in the
product behind only the POS. It was also the only screen in the product with no frame of any kind, at any
width, in any theme. The first frame in this pack is the first look anyone has taken at it.

## What the frames found, in the order the frames found it

### 1. A built-in role was a wall of dead checkboxes

Six built-in roles, each drawing **one disabled checkbox per permission code** - 57 greyed boxes each,
324 dead controls on the real permission list - with the same "these controls are locked" paragraph
repeated inside every card. It is not a read-only view: the eye has to find the nine ticked boxes among
the forty-five that can never be ticked, and the reason is louder than the facts.

**Now**: a built-in role shows what it grants - the Arabic name of each permission with its code, as
chips - and the reason appears **once** in the header. A person without `settings.users` gets the same
reading view for a custom role, because they can read a role and not edit it. `R1populated`, `R2viewer`.

### 2. Save was enabled on every custom role at all times

A manager could not tell an edited role from an untouched one, and pressing the button wrote a no-op -
the same defect as an error state that names a retry and offers no control. **Now** the button is
disabled until the boxes differ from the row the server sent, **in either direction** (a permission
unticked is a change), with the count of changes beside it. `R1populated` asserts `save.disabled === true`.

### 3. What four seats found that the first pack did not

Three seats scored the first six frames (6, 7, 8, 7) and every finding named a frame. Five changes follow
from them, and each one is a state the pack now carries:

- **The commit is reachable from the act.** At 1440 the custom card had no closing border inside the frame
  and at 390 the save row sat about three and a half phone screens below the card top, so ticking a box
  near the top changed nothing visible and offered nothing to press. A dirty card now carries its commit as
  a sticky bar. **The dirty state did not exist before this**, so it has its own state and frame
  (`R11dirty`).
- **The dialog carries the inventory.** It named the role and the consequences, then asked a manager to
  confirm deleting something whose grants and holder count sat behind a 40% scrim. It prints both now, and
  says «لا يحمل هذا الدور أحد» rather than printing a zero (`R5confirm`).
- **The header carries the number the screen exists for.** «المستخدمون: 1» was there and «ممنوحة 3 من 57»
  was not, on a screen whose one question is whether a role holds a permission.
- **A search over code and Arabic label** (`R10search`): 57 codes and 17 groups with nothing above them is
  a ~3,200px scan for a two-second question. Collapsing the groups was the alternative and it makes the
  reader guess which group holds the code.
- **A heading that is a row is not a heading.** The group legend and the rows under it were the same size
  and the same colour at 4x, so a section was marked by nothing but a line break. Larger, semibold, ruled
  off from the group above.

**And one the frames could not show until a real stack shot them**: a built-in role holding every
permission drew 57 chips and made its card taller than the viewport. The header carries the count, so the
chips stop at twelve and the rest is «و45 غيرها».

### 4. The failure sentence asserted a cause the screen had never established

`R6createfail` printed «تعذر إتمام العملية. تأكد أن برنامج الصيدلية يعمل على هذا الجهاز، ثم أعد المحاولة»
for a **409 that refused a duplicate role code** - one endpoint answered, and the shell, the nav and the
tabs all answered on the same load. The sentence told the person to check the one thing that demonstrably
worked; they check, they find it running, and they retry into the same refusal.

The cause was in `formatApiErrorMessage`: a code the dictionary does not know fell straight to the generic
sentence and **threw the server's own message away**. It now returns the server's message when that message
is written in Arabic, and falls back only when there is nothing of the user's language to show. The frame
now reads «الرمز مستخدم بالفعل». **This is a shared string on every screen, so the fix is in the shared
function rather than in this screen's error branch.**

### 5. The target size, which was two different defects wearing one number

| | base | tip |
|---|---|---|
| 1440 (mouse, floor 32) | 32 under the floor | **0 under the floor**, 35 hittable |
| 390 (mouse, floor 32) | 4 under, 6 below the fold under | **0 under the floor**, 6 hittable, 8 below the fold |
| 1440 (pointer:coarse, floor 44) | 32 under | **0 under the floor** |

**The floor is the pointer, not the width**: 44 under `pointer: coarse`, 32 otherwise. A 36px `sm`
control at 1440 with a mouse is **at** the floor, not under it - the product's own rule, and the
distinction that caught a wrong instruction earlier tonight.

**The per-control column** (`target-size-raw.json`, taken by hit test - centre inside the viewport AND
`elementFromPoint` at that centre landing on the control or inside it):

| control | role | box at 1440 | box at 390 | floor | verdict |
|---|---|---|---|---|---|
| permission checkbox | `row` (the label that toggles it) | 409x44 | 276x44 | 32/44 | pass |
| create form label «رمز الدور» | `label` | 624x36 | 276x36 | 32/44 | pass (was 624x22) |
| create form label «اسم الدور» | `label` | 624x36 | 276x36 | 32/44 | pass (was 624x22) |
| create form fields | `input` | 624x44 | 276x44 | 32/44 | pass (below the fold at both) |
| save / delete / create | `button` | 36-40 tall | 44 | 32/44 | pass |
| shell chrome (tabs, rail, menu) | `a` / `button` | 44x44 | 44x44 | 32/44 | pass |

**The two mechanisms, and the one that does not exist.** The 16x16 boxes became **rows**: the label
around a checkbox is what toggles it, it takes the product's own `min-h-11`, and the shared `Checkbox`
primitive gained `hint` so the permission code stays visible on the row (LTR) without a second element
outside the target. **Padding on the input was tried first and does not exist**: the rule applied,
`box-sizing` measured `content-box`, and the control still measured **16x16**, because a native checkbox
ignores padding. That is why the gate now measures a checkbox or radio **as the label that toggles it**,
and skips a label bound to a **disabled** control - a thing that cannot act cannot be mis-pressed.

## The states, and the frames

Nine states, each with its own assertion, shot at 1440x1000 and 390x844 in light and dark: **36 frames**
in `/downloads/roles-shots/`. A frame that does not prove its row is not a capture, so the assertion runs
in the page after the settle and before the shutter, and a run whose assertion fails writes nothing.

| state | what it proves | how it is reached |
|---|---|---|
| `R1populated` | built-in role as grants (3 chips), custom role as 8 rows, no disabled box, Save disabled | default fixture |
| `R2viewer` | no `settings.users`: both roles as grants, no boxes, no create form | `role=viewer` |
| `R3empty` | the empty state, not a blank page | `plant=/api/v1/roles` |
| `R4error` | a failed read says so and offers «إعادة المحاولة» | `fail=/api/v1/roles` |
| `R5confirm` | removal is confirmed and the dialog names the role | deletable fixture + click |
| `R6createfail` | the create form's error branch, scrolled to, with the server's own refusal in it | two fields typed, 409 answer |
| `R7emptyform` | Create is disabled until both fields carry text | default fixture, scrolled to the form |
| `R8loading` | a read that never answers shows a spinner, not an empty list | `hang=/api/v1/roles` |
| `R9dense` | **the screen at its real size: 57 permission codes, 17 groups** | `query=all-permissions` |
| `R10search` | three letters narrow 57 codes to the group that holds the answer | `query=all-permissions` + a typed filter |
| `R11dirty` | the commit follows the thumb: the save bar is on screen when the form is dirty | one row clicked |

`R9dense` exists because the fixture carries eight codes and the product ships 54 - a frame of eight
rows is a frame of a sample reported as the population, which is the exact defect the gate found in its
own page list. It also found a word collision the duplicate scan flags: the page title
«الأدوار والصلاحيات» and the label of the `settings.roles` permission are the same words. **Declared, not
renamed** - the permission that opens a page is correctly named after the page, and the users screen
reads the same vocabulary.

## The eight rounds

Each round names what it looked at, what it changed, and the frame that carries the evidence. **The blind
A/B judge has not run**: it is being routed to the independent scoring seat, and a round whose change
loses that judgement is reverted rather than kept.

| round | question | finding | change | evidence |
|---|---|---|---|---|
| 1 visual review | does the screen read as one thing? | a built-in role was a wall of greyed boxes with the reason repeated in every card | grants as chips, reason once in the header | `R1populated`, `R2viewer` |
| 2 UX/flow | can a manager tell an edited role from an untouched one? | Save was always enabled and wrote no-ops | disabled until the boxes differ, with the count of changes | `R1populated` |
| 3 RTL / Arabic / themes | does it hold in both themes and both directions? | codes are identifiers: they stay LTR inside an RTL row, with the Arabic label first | `hint` renders LTR on the row | all frames, light and dark |
| 4 spacing / type / borders | is the density honest at 57 codes? | rows sat 22px apart with the box floating; a legend sat closer to the previous group than to its own | rows are 44 with the legend as their own heading; the label floor comes from `--control-h-sm` | `R9dense` |
| 5 responsive | 390 with 54 permissions | 54 rows at 390 is ~2,400px of page. Groups stay open: a collapsed group hides the rows a manager came to read, and a hidden control is a control no gate can measure. Recorded as a decision, not an oversight | no change | `R9dense` narrow |
| 6 accessibility | is every pressable thing a target? | 32 under the floor, from two causes | rows, label floor, disabled controls skipped | the column above |
| 7 design-system consistency | is this screen using the product's primitives? | it hand-rolled its checkbox row and its field labels | shared `Checkbox` (+`hint`), `Label` with the control token | `checkbox-field.tsx`, `globals.css` |
| 8 final polish | what is left that a reader would notice? | the create form's error sat below the fold in every frame | `scroll=to:` in the harness; `R6createfail` now frames the alert | `R6createfail` |

## Instrument gaps closed to shoot this at all

1. **A state could not type.** Two in-page ways looked right and left the field empty - the prototype
   value setter with a synthetic `input` event, and `execCommand('insertText')` - because React's
   controlled input re-rendered from its own empty state a moment later. **CDP `Input.insertText` is the
   path a person's keystrokes take**, and the step re-reads the field, so a keystroke that did not land
   fails the run instead of photographing the resting screen. `type=<css>::<value>`.
2. **A state could not name `?hang=`**, so no screen's loading branch had ever been photographed.
3. **A capture could not scroll to a named element**, so any state whose evidence is below the fold was
   shot as the top of the page. `scroll=to:<css selector>`.
4. **A fixture variant read a parameter no URL carried** (`roles=` instead of `query=`), so the deletable
   role fell through to the default fixture and the delete dialog had never been drawn.

## Open, and honest about it

- **The target-size baseline is regenerated and verified.** `--write-baseline` at `8e11652a5` recorded
  **63 controls under the floor** (154 when the gate landed); the run against it on `e4d23fc7` measured
  **63, per page identical, none up and none down**. Per arm: 1440 mouse 11, 390 mouse 11, 1440 coarse
  27, 390 coarse 14. The population is unchanged at 88 page-width rows measured and 4 not measured
  (`receipt`, which renders nothing in the predicate set). **The 63 are named**: twelve 36px launcher
  tiles on `home` (coarse), three 19px date labels on `compliance`, three 22px checkbox rows and a 22px
  link on `inventory`, three 19px links on `notifications`, two 36px controls on `finance` at coarse, a
  22px row on `reports`, a 22px label on `zreport`. **`roles` is 0 in every arm.**
- **The target-size column reports the RESTING state of each page, and a page's error, loading, empty or
  dirty state is a different page it never renders.** The column said 0 under the floor on `/roles` and it
  was right about the 34 controls it measured - and a seat then measured the failed-read state's retry at
  98x36, a control the column could not have seen. **The retry is the instance; the class is that a column
  of resting states was read as a column of the product.** The same gap is why four instruments passed over
  a receive dialog: they all measured the state a screen opens in.
- **The gate's plant is not caught on `pos` at 1440**: the injected 20px button is not hittable there even
  at the centre of the viewport, so the gate refuses its own verdict on a screen it measures correctly.
  The row plants are caught in both directions. This is the design-guards lane's instrument, and it is
  reported rather than worked around.
- **The harness browser has no pointer**, so `(pointer: coarse)` never matches in a default capture: every
  number above at "390" is a mouse measurement at a phone's width. The coarse rows come from the gate's
  emulated mode, and the touch floor (44) is proven there, not in the frames.
- **The blind A/B judge has not run** (see the rounds table).
- **The pack's file names carry a `-scroll-to` token** for the one state that scrolls; the naming used to
  spell the CSS selector into the PNG name, which left the pre-fix frame sitting at the name everyone reads.
