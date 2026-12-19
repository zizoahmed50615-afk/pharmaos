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
- **Deferred:** a stale write from a second administrator is refused nowhere, because there is no
  revision to compare. It is schema work, named to the parent, not bolted onto the screen.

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

## What is not closed

- **The blind A/B judge**, unrun and accepted as unrun.
- **The stale-write refusal**, which is schema work with a decision attached (refuse, do not merge)
  and belongs with the grant table.
- **The pointer floor in frames**: proven by the gate, not by a picture, and said so above rather
  than left to be inferred.
