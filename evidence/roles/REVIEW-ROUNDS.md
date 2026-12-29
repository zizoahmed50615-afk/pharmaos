# /roles: the eight review rounds

Branch `lane/roles-user-centric`, commit `678de7b4`, eleven states, 44 frames (1440 and 390, light and
dark), every state's assertion holding at every arm. The rounds are the owner's charter rounds, in his
order, and each one names the frame that carries it.

**One thing this document does not have: the Hill Climb blind A/B judge.** The parent accepted it
unrun for this lane tonight, and it is recorded here as unrun rather than as passed. Every change
below is the lane's own judgement against a frame, not a reviewer's comparison of two.

**The pair is prepared and waiting for a judge.** `/downloads/roles-hillclimb/` holds two blind pairs
- the permission-grid fix and the deletion-note fix - each with the before and after as `A.png` and
`B.png`, no key in the folder, and the protocol. What is missing is the judge: a lane cannot create an
agent that did not make the change, and a judge this lane prompts is not independent. The pair needs a
fresh reader - a seat, or another lane's agent - and the answer comes back here with the pair number.

## 1. Visual review

**Checked:** does the screen read as one thing - person, then their permissions, then the exception,
then the vocabulary - and does the eye land where the work is.

**Found and fixed, twice, and both only by looking:**
- **«حذف من المخزون» sat in a row immediately above the «sales» heading.** The inventory group has
  four codes and the grid holds three, so the fourth wrapped into a row that read as a sales
  permission - the most destructive code in the list, under the wrong heading. The DOM was correct
  and the layout was not, which is why no assertion saw it. Each group is now its own bordered block
  with its heading inside it. Fixed in `9e367300`; the frame is `R9roles-...-desktop-light.png`.
- **The deletion note appeared on built-in roles.** «الدور ده مستخدم من 1 مستخدم، انقلهم على دور تاني
  الأول» was rendering beside a role that can never be deleted, describing an action that would
  unlock nothing. Fixed in `a437f756`; frame `R10edit-...-desktop-light.png`.

**Evidence:** `R1manager` (resting), `R9roles` (the fourth section), `R10edit` (the editor open),
`R11delete` (the confirmation), both widths, both themes.

## 2. UX and flow

**Checked:** can a manager do the four jobs - read what a person holds, add an exception, create a
role, correct or remove one - without a dead end or a control whose only outcome is nothing.

- The exception form **does not exist until the tick is on**, rather than existing disabled: a
  disabled form still tells a manager the thing is one click away.
- A grant the role already covers reads «ممنوحة بالفعل عبر الدور» **with its reason still legible**,
  and stays revocable: the reason is the only record of why it was asked for.
- A role somebody holds cannot be deleted, and the row says what to do first rather than hiding the
  button.
- Creating a role that grants nothing is allowed and warned about beside the button, because an empty
  role is a legitimate thing to build up later.
- **Deferred, and now parked (§10):** a stale write from a second administrator is refused nowhere,
  because there is no revision to compare. It is schema work, named to the parent, not bolted onto the
  screen, and it no longer holds this screen.

## 3. RTL, Arabic, and both themes

**Checked:** Latin codes inside RTL rows, the Arabic register, and whether a state carried by a fill
survives the dark theme.

- Every permission code renders `dir="ltr"` and stays a code; the Arabic around it does not move.
- The expiry field is `dir="ltr"` with a `31/01/2027` example, because a date is a number sequence
  and a native date control speaks the browser's language - the frame that started this showed
  `mm/dd/yyyy` inside an Arabic screen. Fixed in `fe8eeb9c`.
- **Found by the frame:** a fixture role code printed as the raw key `role.stock_clerk` beside a
  person's name. The six built-in codes are super_admin, branch_manager, pharmacist, cashier,
  data_entry, viewer; the fixture invented a seventh. Fixed in `5d76c40f`.
- Both themes are shot for all eleven states; the badges, the warning and the danger button keep
  their contrast in dark.

## 4. Spacing, borders, padding, typography

**Checked:** the box model of every block, and whether a group's boundary is visible rather than
implied.

- Each permission group is a bordered block with its heading inside, so a group cannot bleed into
  the next one whatever it contains.
- Rows are `min-h-11`; the checkbox row is the target and the box is the box.
- **Found by the gate:** «الدور» as a bound `<label>` measured 22x44 at 1440 (under the 32 a pointer
  needs) and the role select carried `h-9`, measuring 36 instead of the primitive's 44. Both fixed in
  the screen in `8167e45c`, not added to the baseline.

## 5. Responsive and devices

**Checked:** all eleven states at 390, not only the resting one.

- The person chips wrap to two rows at 390 without clipping; the role select takes the row.
- The delete confirmation fits a phone with both buttons at the 44px floor.
- The dense state - one person holding all 57 codes - is shot at both widths; it is a long scroll at
  390 and that is the truth of 57 rows rather than a layout defect.
- **The pointer caveat applies to every frame:** the harness browser reports no pointer, so a capture
  at 390 is a mouse measurement at a phone's width. The 44px touch floor is proven only in the
  target-size gate's emulated `pointer: coarse` mode.

## 6. Accessibility and performance

**Checked:** hit targets, labels, tab order, and what a screen reader gets.

- `/roles` measures **0 controls under the floor at 1440** in the target-size gate, down from 2.
- Every checkbox has an id and a matching `<label for>`; the render test asserts it.
- No positive `tabindex` anywhere; DOM order is the tab order.
- The role select carries its words as `aria-label` after the visible label was removed for being too
  small a target, so the name survived the fix.
- The grant form freezes while a request is in flight, so a manager cannot change a selection under a
  running save.
- **A permission group is a fieldset, and its heading is the group's name.** The headings were painted
  text: a screen reader heard four checkboxes and four stray names with nothing joining them, and on
  this screen the cost of a misread group is a permission granted in the wrong namespace. Each group is
  now a `fieldset` whose `legend` is the heading it already drew. The geometry moved where the groups
  are in view - the name now sits on the block's border line instead of inside it, 54,741 pixels at
  1440 in the editor state - and the border itself is untouched. Both states read the binding rather
  than the paint: `groupsBound`, `groupTags: fieldset,fieldset,fieldset`, names
  «المخزون|المبيعات|الإعدادات», so a group that loses its legend fails the state.
- **A failed read is announced, not only drawn** (§10 has the parking rule for the refusal that is not
  here): the load-failure sentence and the way out are one `role="alert"`, and the retry button stays
  outside it. R4error reads the announcement and fails a screen that paints without it.

## 7. Design-system consistency

**Checked:** whether this screen uses the product's primitives or its own versions of them.

- Card, Badge, Button, Input, Select, Checkbox and ConfirmDialog are the shared components; the only
  local decisions are layout.
- The empty and failure states use the same shapes as the rest of the app, and the failure copy says
  what happened and offers the retry - it does not diagnose the device, which was the class of defect
  the shared fallback carried.
- The permission grid groups by the code's own prefix, which is the API's vocabulary, in both the
  create form and the editor, so the two forms teach one thing.

## 8. Final polish

**Checked:** the copy, the counts, and the things that are only visible when nothing else is wrong.

- The count reads «ممنوحة 4 من 8»: the union against the code list, not the role's grants.
- The empty state names the next action - add the first person on the users screen - rather than the
  absence.
- **58 dictionary properties the role-centric screen left behind were deleted**, because a key
  nothing reaches is copy no screen renders. They come back with the editing and deletion that now
  exist, from history, if they are needed again.
- The failure state keeps its title and its retry, and the «تأكد أن برنامج الصيدلية يعمل» sentence is
  gone from it.

## 9. The blind pair, and what it found

Two pairs went to a reader who made neither change, with no key and no commit history.

**Pair 2 - the deletion note. The change stands.** The judge picked the after image, and its reason
is the change seen from outside: both sides print «الدور ده مستخدم من 1 مستخدم، انقلهم على دور تاني
الأول» once under the disabled «حذف الدور», and the before image printed it a second time inside the
`data_entry` card, where there is no delete control within 500px. It checked the wording at 3x on
both sides and confirmed the two strings are identical, so it charged placement and not copy. That is
the fix - the note appears only where deletion is possible - confirmed by someone who did not write it.

**Pair 1 - the group cards. The change loses, and the loss is narrower than the pick.** The judge
picked the before image: at 1440 the after image puts each checkbox about 300px from its own label,
and it prefers the tighter unit. It also said a visible group boundary is worth keeping where a group
is merely spaced apart.

Both were true, and that is the finding. The change was two things at once - a bordered block around
each permission group, and a switch of the checkboxes inside from a flex row to a three-column grid -
and the grid is the spacing the judge rejected. So the round is settled by keeping the half it
endorsed: the boundary stays, the grid goes, and the groups read as groups without the drift.

**The first cut of pair 1 was not framed identically**, and that is recorded because it is what the
method produced about itself: both frames scrolled to the same element, but the content above it had
grown by 160 lines between the two commits, so one frame held the section's heading and the other had
it cropped above the viewport. The judge compared a boundary that was present in one frame and out of
the other, and its pick was for a boundary both screens have. The re-cut is one state, one viewport,
no scroll, and a pixel diff that is identical above the change.

**The re-cut fixed the anchor, and it did not fix the change.** The re-shot pair is one state
(`R9roles`), one viewport (1440x2200) and no scroll, so nothing is cropped: the two frames differ from
y=1838 down and every pixel above that row is identical, which is the property the first cut lacked. But
the after frame in that pair still carries the three-column grid inside each group - the half the judge
rejected - so the pair now asks the right question of the wrong change. What the round settled on is the
boundary without the grid, and the pair that tests exactly that (boundary against no boundary, every
other pixel identical, same state, same viewport, no scroll) is pair 1 v3 in
`/downloads/roles-hillclimb-v3/`, and it has now been judged.

**Pair 1 v3 - the boundary. The change stands, on a measured reason.** The judge picked the bordered
version, and not on taste: the association margin between a group's heading and its own first row is
3-4px in the unbordered frame and about 20 in the bordered one, and for a permission editor the cost of
misreading a group is a grant in the wrong namespace. Two caveats come with that pick and are kept with
it rather than argued away. First, the bordered frame moves separation and enclosure together, so the
pick does not say which of the two did the work. Second, if the concern is only visual weight, the same
45px of association could be bought with padding and no border. The border ships, and the log says what
it is doing: two jobs, one of which is proved.

## 10. Parked: the stale-write refusal, and why it is not this screen's item

**What it is.** Two administrators hold the role editor open. Both read the same role; both save. The
second save wins and nothing compares the two, because nothing on the row it writes carries a version
to compare. The loss is silent: the first administrator's change is gone and neither of them is told.

**Why it is schema work and not a screen change.** A refusal needs a value to compare against, and that
value does not exist. `role` and the grant rows have no revision column; `listRoles` returns no version;
`setRolePermissions`, `renameRole` and `deleteRole` accept none. A screen can only refuse a write it can
tell apart from a fresh one, and a comparison made in the browser would be against the moment *this tab*
read rather than the row's own version, which refuses correct writes from a slow tab and accepts stale
ones from a fast one. That is worse than no instrument.

**Why it is not bolted on here.** The refusal also carries a decision the screen does not own: whether a
conflict refuses and shows both versions, or merges and records what it merged. The revision lands on the
grant table, and the same change decides the merge. Bolting a half of it onto the screen would put the
decision in a place that cannot make it.

**What the screen does today.** Nothing false. No control, label or sentence on `/roles` claims to detect
a concurrent write - checked in the copy as well as the code - so a manager is not told they are
protected when they are not. The gap is in the data and the screen does not paper over it.

**Where it goes.** Its own item, with the grant table's schema change. It does not hold this screen's
score: if `/roles` reaches 9 without it, the screen ships and the refusal is tracked on its own.

Parked 2026-12-20 on the instruction that it is schema work and must stop holding the screen.

## What is not closed

- **The pointer floor in frames** is proven by the gate, not by a picture, and is said here rather
  than left to be inferred.
- **The stale-write refusal** - parked in §10 with its reason, its own item with the grant table. It does
  not hold this screen.
- **A search that matches nobody** now has its own message, its own words and a way back, and a state
  that types a name nobody has. The true empty and the filtered empty are two sentences because they
  are two situations: «the pharmacy has no users yet» and «nothing matched what you typed».
