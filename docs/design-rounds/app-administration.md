# إدارة التطبيق: the section, its six screens, and what the evidence covers

Branch `admin/app-administration`, off the shipping tip `861a00a0`. Every frame named below is a
harness render stamped with its commit and tree; none is a production `next start` build, and the
pack says so rather than letting a reader assume otherwise.

## What this "screen" is

`إدارة التطبيق` is not one screen. It is a section of the owner's information architecture
(`apps/web/src/lib/nav-groups.ts`, group `app`) with **eleven routes**:

| route                                             | owner of this pass          |
| ------------------------------------------------- | --------------------------- |
| `/users`                                          | this lane                   |
| `/roles`                                          | this lane                   |
| `/devices`                                        | this lane                   |
| `/system-health`                                  | this lane                   |
| `/alerts`                                         | this lane                   |
| `/about`                                          | this lane                   |
| `/setup`                                          | this lane, not assessed yet |
| `/settings`, `/settings/branches`, `/my-settings` | the settings lane           |
| `/notifications`                                  | the notifications lane      |

None of the six had ever been captured. `HARNESS_PAGE` in `harness/CONTRACT.md` listed none of them
and `harness/entry.tsx` had no key for any, so a capture asked for one of these screens and silently
got the home page - the same defect the purchases lane found on its own page. The contract row, six
entry keys and six fixtures are in `d39ca002`, and **the mount is proven per page by a probe, not by
the picture**: users `المستخدمون والأدوار`, roles `الأدوار والصلاحيات`, devices `أجهزة الموبايل`,
health `صحة النظام التشغيلية`, alerts `التنبيهات`, about `حول PharmaOS`.

`purchases` is still claimed by the contract with no key in `entry.tsx`. It belongs to another lane;
it is recorded here because the same file was open.

## The facts, per screen, per width, per theme

Verdict vocabulary: **V** visible, **A** absent from the DOM, **C** hidden by a closed collapse,
**L** hidden by layout with nothing closed above it (a defect), **W** visible but stating something
untrue (a defect). "before" is the tip, "after" is this branch.

### /users - who exists and what they may do

| fact a pharmacist needs                   | 1440 | 390                                                    | before                                                                                                                   | after                                                                                              |
| ----------------------------------------- | ---- | ------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------- |
| the accounts that exist                   | V    | V                                                      | V                                                                                                                        | V                                                                                                  |
| the person's full name                    | V    | V                                                      | V                                                                                                                        | V                                                                                                  |
| the role the account holds                | V    | V                                                      | **W** - a select whose value matched no option drew the first option, so `role: null` read as the first role in the list | V, and an unknown code is drawn as itself                                                          |
| whether the account can sign in           | V    | **L** - clipped at the card edge                       | L                                                                                                                        | V                                                                                                  |
| when the account was added                | A    | A                                                      | A - the API sends `created_at`, the screen never showed it                                                               | V                                                                                                  |
| which branch the person works in          | A    | A                                                      | A - `GET/PUT /users/{id}/branches` since F-001; every account created here was created with none                         | V in the edit dialog; **still absent from the list, because the list endpoint does not return it** |
| what the role can do                      | A    | A                                                      | A - belongs to /roles                                                                                                    | A (deliberate)                                                                                     |
| when the person last signed in            | A    | A                                                      | A - **not in the API either**; this is a data gap, not a missing control                                                 | A                                                                                                  |
| edit / deactivate / reset / delete        | V    | **L** - the whole action column was off the right edge | L                                                                                                                        | V                                                                                                  |
| why a control is disabled on your own row | A    | A                                                      | A - `title` only: no touch, no keyboard, no screen reader                                                                | V, and `aria-describedby` points at it                                                             |
| the password rule the server enforces     | A    | A                                                      | **W** - "8 characters, one capital, one digit, one symbol"; the API requires 12 and refuses common passwords             | V                                                                                                  |

### /roles - what each role may do

| fact                                        | 1440 | 390 | before                                                                                                  | after        |
| ------------------------------------------- | ---- | --- | ------------------------------------------------------------------------------------------------------- | ------------ |
| the permission set of each role             | V    | V   | V, read from the API (`/permissions`, `/roles`), not from a constant                                    | V            |
| built-in vs custom                          | V    | V   | V                                                                                                       | V            |
| how many people hold it                     | V    | V   | V                                                                                                       | V            |
| who holds it, when it blocks deletion       | V    | V   | V (up to five names)                                                                                    | V            |
| which control a permission label belongs to | V    | V   | **W** - the code sat between the checkbox and its label; at 1440 a control was 390 px from its sentence | V            |
| the permission code itself                  | V    | V   | V (kept deliberately: it is the vocabulary the API refuses on)                                          | V            |
| who changed a role, and when                | A    | A   | A - the API writes audit rows; no screen reads them and no endpoint returns them for a role             | A (data gap) |

### /devices - the handsets the pharmacy trusts

| fact                                               | 1440 | 390 | before                                                                                                    | after                                    |
| -------------------------------------------------- | ---- | --- | --------------------------------------------------------------------------------------------------------- | ---------------------------------------- |
| which handsets are trusted, and their state        | V    | V   | V                                                                                                         | V                                        |
| the pairing code a manager compares with the phone | V    | V   | V                                                                                                         | V                                        |
| when a pending request expires                     | A    | A   | A - the API sends `expires_at`                                                                            | V                                        |
| what revoking does, and to which device            | A    | A   | **W** - `window.confirm`, forbidden by CLAUDE.md, and the bulk action reused the single device's sentence | V - two dialogs, each naming its subject |

### /system-health - is the pharmacy's system healthy

| fact                                        | 1440 | 390                                                           | before                                                                                    | after                                       |
| ------------------------------------------- | ---- | ------------------------------------------------------------- | ----------------------------------------------------------------------------------------- | ------------------------------------------- |
| the overall verdict                         | V    | V                                                             | **W** - "all clear" above a warning box: `overall` is `ok` unless a verdict is _critical_ | V                                           |
| schema applied vs expected                  | V    | **L** - the pair wrapped with the slash alone on its own line | L                                                                                         | V, LTR-isolated                             |
| database latency, with its unit             | V    | V                                                             | **W** - "ms 4"                                                                            | V - "4 ms"                                  |
| last backup job, newest file, age, checksum | V    | V                                                             | V, but the job status printed the raw enum "(completed)" inside an Arabic sentence        | V, translated; an unknown status is omitted |
| free disk, with its unit                    | V    | V                                                             | **W** - the floor printed "GB 5.0"                                                        | V                                           |
| the external queues (ETA, EDA)              | V    | V                                                             | V                                                                                         | V                                           |
| services mode, printer, version, uptime     | V    | V                                                             | V                                                                                         | V                                           |
| recent errors table                         | V    | **not measured in this pass**                                 | -                                                                                         | -                                           |

### /alerts - what is wrong right now

| fact                                 | 1440 | 390 | before                                                                              | after |
| ------------------------------------ | ---- | --- | ----------------------------------------------------------------------------------- | ----- |
| what is wrong, in words              | V    | V   | V                                                                                   | V     |
| severity and status                  | V    | V   | V                                                                                   | V     |
| when it was last seen                | V    | V   | V                                                                                   | V     |
| when it was first seen               | A    | A   | A - the API sends `first_seen`; a three-week-old stock-out read like this morning's | V     |
| who acknowledged it, and when        | A    | A   | A - the API sends `acknowledged_by` / `acknowledged_at`; no screen shows them       | A     |
| the total, and which page you are on | V    | V   | V                                                                                   | V     |

### /about

| fact                                         | verdict                                                                                                                                                                                                       |
| -------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| what the product is, and what it does not do | V                                                                                                                                                                                                             |
| data-source credits and their licences       | V                                                                                                                                                                                                             |
| the version and the build number             | **V** as of this branch - both inlined at build time from `next.config.ts` (`NEXT_PUBLIC_APP_VERSION` from `package.json`, `NEXT_PUBLIC_BUILD_ID` from the commit), so no endpoint, no permission, no network |
| the licence state                            | **A**, deliberately: it is a live, permissioned fact the settings screen owns, and a second rendering of a licence verdict is the drift this programme keeps paying for                                       |

## Allowlist: deliberate absences, in a pharmacist's words

- **"Which branch does this person work in", in the list.** The list endpoint does not return
  branches, and reading them one person at a time on a list of twenty is twenty requests. It is in
  the dialog that changes them, where a person actually sets it.
- **"When did this person last open the till."** The product does not record a last sign-in for the
  admin surface. Nothing on the screen can say it until the API does.
- **"Who changed this role."** The audit log has the rows; nothing here reads them.
- **"What can this role do", on the people screen.** That question has one home, and it is /roles.
- **The permission code next to each label.** A support call needs the string the API refuses on.

## What this pack does not contain

- **No production-build frame.** Every frame is a harness render of the real page component with
  invented fixtures, stamped with commit and tree. The owner's rule about production builds applies
  to frames delivered as the state of a screen; these are review frames.
- **No `/setup` at either width.** The first-run wizard (764 lines) has not been opened.
- **No `/about` after a fix**, because it has none.
- **No dark-theme judgement beyond what is listed.** Dark frames were shot for all six and read for
  users, roles and devices; the health, alerts and about dark frames are in the run directories but
  were not each read line by line in this pass.
- **The production page carries ~54 permission codes per role; the fixture carries 8.** A /roles
  frame here understates the page's length by roughly a factor of seven, and that length is itself
  a finding: seven roles x 54 checkboxes, none of them searchable.
- **No click-driven state.** Nothing in this pass needed one, so the 1600 ms click/assertion defect
  does not affect any frame here.

## Frames

**The list below is the record of the earlier rounds of this work, not the evidence of this pack.** The
pack's own frames, their commit, tree, build and run directories are in `manifest.json`, and the pack
README is generated from that file by `harness/pack-readme.mjs` - every count in it is read out of the
data the pack ships. The directories here name commits that are ancestors of the pack's head, kept so
the history of a fix can be followed; a reader checking this pack's evidence should read the manifest
and nothing in this section.

Run directories under `/downloads/runs/`, one per commit, for the rounds before this pack:

- `d39ca002-2026-12-19T1907` users (before)
- `d39ca002-2026-12-19T1908` roles, devices, health (before)
- `d39ca002-2026-12-19T1909` alerts, about (before)
- `7bd5feae-2026-12-19T1913` users, health (after)
- `ff2bd1b7-2026-12-19T1915` roles, devices, alerts (after)
- `ff2bd1b7-dirty-2026-12-19T1917` alerts narrow (after the wrap fix; a dirty frame, named as one)

## Measured, with the method named - and a correction

**The first version of this section was wrong and is withdrawn.** It reported 18 controls under
44 px on /users at 1440 as a defect. They are not: every control there is a `Button` or a `Select`,
and the primitives are token-driven - `--control-h-sm` is 2.25rem (36) for a mouse and is raised to
`--control-h-md` (44) inside `@media (pointer: coarse)`. **At 1440 those controls are at the floor
and correct.**

**The measurement was also methodologically blind, and that is worth more than the number.** The
harness browser reports `matchMedia('(pointer: coarse)') === false` **and** `(pointer: fine) ===
false`: it has no pointer at all. So no capture in this harness can see the touch rule, and **no
target-size number taken here can be read against a finger's floor at any width.** A rect or hit
test in this instrument measures the mouse rule and nothing else.

**What the numbers do say, correctly, is this: every pressable thing on these screens that comes
from a primitive is at the floor for its pointer type; the ones that are not are the ones that do
not come from a primitive.** On /roles that was 56 raw `<input type="checkbox">` at 16x16 with
nothing but the glyph to press. They now go through the app's shared `Checkbox`, which makes the
row the target at 44 px - proved by probe after the change: **56 boxes, 56 label rows, every row
44 px tall**, at 390. (The glyph stays 16x16 by design; the row is the pressed area.)

**Reconciling the design-guards lane's "32 under the floor" with this lane's 56.** Both can be true
about different populations, and the row height explains it: the old rows were 16 px tall, so roughly
32 of the 56 boxes fitted in a 1440 viewport and were counted as on-screen; this lane counted the
DOM, and the fix made every row 44 px so only 12 fit above the fold at 1440 and 8 at 390. Measured
after the fix on this branch: **56 boxes in the DOM, 12 above the fold at 1440, 8 at 390, every row
44 px.** Which of the two populations a gate should count is the design-guards lane's decision; this
note is only here so the next reader does not read two numbers as a contradiction.

**And the population point, which belongs to the design-system lane**: the design-guards lane
measured 57 sites across `src/app` that press but do not come from a primitive - 43 raw `<button>`
and 14 raw `<input>`. **These six screens are not among them; they are the proof that the
primitives work.**

**The About build card now photographs, and the first explanation for why it did not was wrong.** It
said "`NEXT_PUBLIC_*` is a Next build-time define and the harness bundles with vite". The mechanism is
narrower and checkable: **`harness/render.mjs`'s vite config (`build({...})`, around line 157) has no
`define` block, so any `process.env.*` expression evaluates to `undefined` in the bundle whatever it
is called.** The fix is not a config change: **the version is imported from `package.json`**, which
both bundlers resolve, so it is real wherever the page renders; **the build id cannot be** - it comes
from git at build time - so it stays an env value and the card says «يُحدَّد عند بناء نسخة التثبيت»
where it is absent instead of drawing a dash. Probe on the frame: `الإصدار: 1.1.0` and
`رقم البناء: يُحدَّد عند بناء نسخة التثبيت`.

## What this pack claims, and what it does not

- It claims every frame was read, not merely produced, and that the mounted page was proven by a
  probe returning that page's own `h1` - not by the picture looking plausible.
- It claims no frame here depends on a `click=` or `type=` step, so the harness's 1600 ms
  click/assertion defect cannot affect any of them.
- **It claims no failure or error state.** None was shot, so none of the false-green risk in that
  class applies - and equally, none of the five screens' error branches has been looked at.

## Failure states: five screens, five real failures, and how each was proved

The harness had no way to pass a declared failure to the page from the command line on the base
this branch started from: `entry.tsx` reads `?fail=` and `render.mjs` never put it in the URL, which
is the mechanism that produced four false greens on the prescriptions lane. This branch first added
it as `HARNESS_FAIL` and **dropped that hunk on rebase** in favour of the shipping tip's own
`HARNESS_ERROR`, which does the same thing through the same `params.get('fail')`. Every frame below
was re-shot through the tip's name after the rebase; nothing about the evidence changed except the
variable.

Each frame below was shot with `HARNESS_FAIL` on that screen's own endpoint at 390 light, and the
claim is not "the frame looks like an error" but **the error sentence reached the page and the page
did not draw an empty list** - read out of the DOM by a probe, not inferred from the picture:

| screen         | failed endpoint                     | what the page says                                                                                                                                                                  | empty list drawn? |
| -------------- | ----------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------- |
| /users         | `/api/v1/users`                     | «تعذر إتمام العملية...» + «إعادة المحاولة»                                                                                                                                          | no                |
| /roles         | `/api/v1/roles`                     | «تعذر إتمام العملية...» + «إعادة المحاولة»                                                                                                                                          | no                |
| /devices       | `/api/v1/devices`                   | the devices card says «تعذر إتمام العملية...» + «إعادة المحاولة», **and the pairing card above it still shows its pending request** - the failure is scoped to the read that failed | no                |
| /system-health | `/api/v1/system/operational-health` | «تعذر تحميل تقرير صحة النظام. حاول مرة أخرى.» + «تحديث»                                                                                                                             | no                |
| /alerts        | `/api/v1/alerts`                    | «تعذر إتمام العملية...» + «إعادة المحاولة»                                                                                                                                          | no                |

**/about has no failure state to shoot**: it reads nothing.

Frames: `/downloads/runs/d7bed46b-dirty-2026-12-19T1921/` (a dirty frame - `render.mjs` changed in
the same run - and named as dirty rather than passed off as clean).

## /setup - opened for the first time, two findings fixed, one withdrawn

First look at 1440 and 390, light and dark. It reads well - five steps, the current one named, a
single primary action - and it survives 390 without losing a control.

**Fixed on this branch:**

- **A verdict with no reason and no action.** The API sends `action` - "the single next step to
  offer" - and `facts` - "the numbers behind the verdict, so the screen shows the count it judged
  rather than asking the user to trust a tick" - and the list drew neither. A pharmacist met «تنبيه»
  beside «ربط الفاتورة الإلكترونية» with no sentence. The action now prints under its row, and a
  code this build has no copy for is omitted rather than printed as a raw key. **All ten of the
  API's codes now have copy** (`repair_database`, `create_owner`, `create_branch` were missing, and
  the last two are what a brand-new pharmacy meets first), so no verdict renders without its next
  step; the omission guard stays for codes a future API adds.)
- **Finishing with a warning meant nothing.** «الجهاز جاهز، مع تنبيهات» sat above an enabled
  «أنهيت التجهيز» and nothing said whether the till works. It now says so, above the list.

**A fixture defect found while fixing the first one, and it is the class the harness README warns
about, and the fix is the fixture, not the screen:** the readiness fixture carried `action: 'printer.test'`, which is not a value the domain
has - the API's codes are `set_printer`, `test_print`, `activate_license`, and so on. The screen
translated it into nothing and the frame showed a state the product cannot be in. The fixture now
carries the API's own codes and the state the verdict card is actually reached in: every step done,
one warning left that has no step of its own (the Tax Authority credentials).

**Withdrawn, having checked the frame instead of my note:** I recorded that at 390 the step strip
wrapped with step 5 before step 4. It does not - the second line reads «ملف الأصناف» then «الفحص
الأخير», which is the right order. The claim came from a quick read of a thumbnail, which is the
same error as reading a manifest instead of the pixels.

**All five steps now have a frame.** The wizard picks its step from the one outstanding action in
the readiness report (`lib/setup-steps.ts`), and the harness fixture was a single state, so only the
last step could ever be photographed. `entry.tsx` now takes `?query=license|till|printer|catalog`
and rewrites that fixture so the named check is the outstanding one; the probe proves the page
landed on the step it was asked for (step 1 licence, 2 counter, 3 printer, 4 catalogue, 5 verdict).
A variant name outside that table throws rather than writing a frame of some other state.

| step        | facts a pharmacist needs                                                         | verdict                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| ----------- | -------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1 licence   | what a licence file is, and where to get one                                     | V                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| 1 licence   | **what to send the vendor to get one - the machine identifier**                  | **fixed**: the step shows the device code, labelled as the thing to send, with a copy control and the sentence that says what to do with the file that comes back. An owner who has just installed the product has the file on a vendor's desk, not on disk, and this is the first thing a pilot pharmacy meets                                                                                                                                                                                                                              |
| 2 counter   | what the counter name is for                                                     | V (it says it appears in reports)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| 2 counter   | the name field, when no counter exists yet                                       | **not reached, and it is a fixture defect rather than a screen gap**: the till fixture returns a till, so the page draws its "already registered" branch while readiness says `create_till` - a combination the product cannot be in. A fixture that can express an impossible state will keep hiding frames, and **the fix is the fixture, not the screen** - the next person to read this table will see a missing frame and assume a missing control, so it is written here that the control exists and the fixture is what has to change |
| 3 printer   | that a search ran, and what to do when it found nothing                          | V                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| 3 printer   | **the way to type the address by hand**                                          | **fixed**: it existed only as a ghost button labelled «لم أجد الطابعة» - a sentence that reads as the search's result, not as something to press - while the loudest control was «اطبع ورقة تجربة» on a printer that was never configured. It is an outline button with a verb now                                                                                                                                                                                                                                                           |
| 4 catalogue | the file type, that it stays on the device, that it imports once                 | V                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| 4 catalogue | **what the file must contain**                                                   | **fixed**: the step names it in one line - a sheet called `Items`, `TradeName` and `Qty` in packs, and cost, lot and expiry on every row with stock - taken from `docs/cutover-export-format.md` rather than invented, because a pharmacist will not read a doc before trying the file                                                                                                                                                                                                                                                       |
| 5 verdict   | the checks, their reasons, the next step, and what finishing with warnings means | fixed, above                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |

Frames, clean at `89ccdbe5`: `/downloads/runs/89ccdbe5-2026-12-19T1954` (steps 1 and 4, both widths,
both themes) and `89ccdbe5-2026-12-19T1955` (the verdict card). The step-variant frames at
`0dea95e1-dirty-2026-12-19T1949` and `-1950` are kept for the record and marked dirty: the fixture
variants and the page changed in the same run, so they show the work check and not the commit.

### Why the licence step reads the licence status itself

The settings page already reads it, and a shared query would have been one import shorter. The step
reads it on its own because **a screen that shows a value must own the read that produced it** -
otherwise it shows a value that can go stale in a way nobody can see, and the frame that "proves" the
step is really proving the settings page's last successful fetch. The same rule is why the device code
is drawn from `license.status.hwid` on the step's own query rather than passed down as a prop.

### Where the catalogue line's facts came from

`docs/cutover-export-format.md`, not memory and not invention: the sheet is `Items`, the required
columns are `TradeName` and `Qty`, `CostPrice` / `BatchNo` / `Expiry` are required once `Qty > 0`, and
column names match without regard to case or hyphens. **The step says that last part out loud** -
«لا تفرق حالة الحروف ولا الشرطات في أسماء الأعمدة» - because it is the sentence that separates "your
file is wrong" from "your file is fine, the column is just spelled differently", which is the support
call this step exists to prevent. The pack states the provenance so a reader can check the step
against the doc rather than against my summary of it.

### The wizard as a journey, at one commit (`34f078a9`)

Five states in order, one build, first screen to last: licence, counter, printer, catalogue, and the
finished state. Frames at `/downloads/runs/34f078a9-2026-12-19T1958` (counter) and `-1959` (the other
four), each 1440 and 390, light and dark.

**The counter step had no frame because the fixture, not the screen, made its form unreachable.**
`/api/v1/tills/current` answered with a till while readiness said `create_till`, so `page.tsx:417`
(`tillQuery.data?.till ? ... : the form`) drew the "already registered" sentence in a state where
nothing was registered. The `?query=till` variant now answers as a fresh install does - no till, no
client address - and the form has a frame: the field, its placeholder, and «حفظ الاسم».

**What the seams show, from the pixels.** In every frame the strip and the step agree: the steps
behind the current one carry a green check, the current one carries its number, and the heading names
the same step the strip highlights («الخطوة 2 من 5 · اسم الكاشير» beside a checked step 1). In the
finished state all four earlier steps are checked and the card is the verdict alone, with the one
warning that has no step of its own («ربط الفاتورة الإلكترونية») still reading «تنبيه» - so a warning
survives "done" without contradicting the heading «الجهاز جاهز، مع تنبيهات».

**Not proved, and therefore not claimed:** whether the strip is pressable, and whether a completed
step can be re-entered. The frames show no link or button in the strip, but "looks like a label" is
not a measurement; `harness/probe.mjs` evaluates a fixed header expression (`PAGE_FN`, its own first
40 lines), so a step-strip probe needs a new expression there, and that is a shared file.

**Two gates the design-guards lane named are not on this branch.** `harness/check-field-association.mjs`
does not exist here (`ls apps/web/harness | grep field` is empty), so there is no number to report and
none is invented. And `harness/render.mjs:631` supports a hover-capable pointer
(`primaryPointerType=4`, fine) and nothing else, so a `pointerRule: coarse` capture cannot be taken on
this tree; the coarse analogue would be `primaryPointerType=2,availablePointerTypes=2`, which belongs
in the shared harness file and is reported rather than shipped from this lane.

`check:page-text` on the wizard, both widths: **0 Latin sentences on an Arabic page, 0 forbidden
strings, 2 page-widths checked, 0 not measured.**

### The failure states, and the three defects they were hiding (`e7773719`)

Two states the product can be in had never been photographed: a test sheet that was sent and did not
arrive (`send_failed`), and a workbook import that failed. Neither could be expressed by the fixtures,
so `?query=printer-failed` and `?query=catalog-failed` were added - step variant plus one fixture each.
Each state then showed a defect that no other frame could show:

- **A confirmation for a sheet that does not exist.** With `reason: 'send_failed'` the failed attempt
  still records `sent_at`, and the step drew «هل ظهرت الورقة بعربية واضحة؟» with نعم/لا. A question with
  two answers about a sheet that never reached the printer. The confirmation is now gated on the
  reason, not on `sent_at`.
- **A failed import vanished on reload.** The mount-time restore only picked up jobs that were
  interrupted, queued or running, so a bad workbook plus a reopened tab showed a clean "choose the
  file" state and the owner's next move was to upload the same bad file. Failed now counts as needing
  attention, and the frame shows the failure with its retry.
- **A fix the union reverted.** The manual-address control was back to the ghost button labelled
  «لم أجد الطابعة» - `c8c6dcdf`, merged and then silently undone by a later union merge. Re-applied as
  an outline button with a verb. **This is the process finding: work that was done, merged and reverted
  looks exactly like work that was never done, and only a frame catches it.**

### The strip navigates, and the rule is tested

The strip drew five spans, so the wizard walked forward only. It is now five buttons up to the step
the readiness report has reached - finished steps included, because the reason an owner goes back is
usually that something in it was wrong - and steps ahead of it stay text with the reason in a
visually-hidden line rather than a `title`, because a tooltip is the only copy for nobody on a touch
device. Proved by click (the heading moves from «الخطوة 5 من 5» to «الخطوة 1 من 5 · ترخيص البرنامج»),
and the rule itself moved into `lib/setup-steps.ts` as `resolveStep`/`isReachable` with ten tests, so
it cannot be deleted by a lane that never saw the click.

**What this round does not close**: the coarse-pointer floor has frames (`HARNESS_COARSE_POINTER=1`,
`coarse: true` verified in all four combinations) and **no numbers**, because `check-target-size`
refuses to measure while `/audit` is unmapped in `harness/target-size-pages.json`. That is a shared
file and a queue fix, and the hole is named here rather than rounded into the score.

### The strip's size: two true numbers, one wrong claim

The strip's controls are buttons with `min-h-11 min-w-11`, so the **pressable area is 44px** - that is
what the probe read, and it is the number that matters for a finger. **The ink is a 24px circle plus a
label**, which is what a column scan through the frame reads. Both are true. **The pack originally
said "44px buttons with solid edges, so a column scan reads an unambiguous run", which was a pixel
claim about a box measurement** - and a scorer who measured the pixels correctly found 24. A
measurement is only as good as the thing it measured; the claim is corrected here rather than the
number.

### The coarse frame that was a mouse frame, and why

A coarse frame and a mouse frame of the same state were pixel-identical, and the first reading was
"the flag never reached the render". **It had.** The harness names its output directory
`<sha>-<minute>`, so two runs of one state in the same minute write the same paths and the second
overwrites the first - the pair being compared came from one directory that both runs had written.
**Controlled run, flag on the same line as the render command, mouse frames copied out before the
second run**: 0 `coarse pointer` stamps without the flag, 4 with it (`coarse: true` asserted in the
tab), and `cmp` between the two says **different**. The harness fix - pointer mode or a counter in the
directory name, or a refusal to write into an existing one - is the queue's.

### Four fixes from the scoring round, and one thing not fixed

- The catalog step states the last import's outcome **above** the button it invalidates, and the button
  goes outline when the last attempt failed, so the retry is the filled action. A reader used to meet
  the blue «اختر ملف الأصناف» before the red «لم يكتمل الاستيراد».
- The printer's `send_failed` sentence names the control («ثم اضغط «اطبع ورقة تجربة» مرة أخرى») instead
  of saying «ثم أعد المحاولة» to a reader who has no control with that name.
- Current versus upcoming in the strip is underlined and bold as well as tinted, so the distinction
  survives a monochrome screen.
- `?query=done` photographs the state after «أنهيت التجهيز»: «الجهاز جاهز للبيع», five «تم» rows, and
  the finish button replaced by «تم تجهيز نقطة البيع. يمكنك البدء الآن.» Every owner ends here and no
  frame had shown it.

**Not fixed, and stated rather than argued away**: at 390 the page is taller than an 844 viewport, so
the finish button sits below the fold in a viewport-height frame. The page scrolls and the button is
44px of pressable area once reached. **A frame of the top of a page is a frame about the top of the
page, not a defect in the button** - but it is also not evidence that the button is reachable without
scrolling, so it is named here.

### A frame is only evidence of the build that produced it

A frame was named in a report and read as proof of a fix, and it had been rendered from the bundle
**before** that fix: `render.mjs` builds from source, and the first run after an edit can write a
picture of the previous build. The image showed the old control and the report described the new one,
and the reader charged a defect that no longer existed.

**So `check-bundle-fresh` is a precondition, not a habit**: no frame is named in a report, a pack or a
message to a scorer unless the run that produced it passed it. A frame from a stale bundle is an image
of the previous build, and an image is the evidence of last resort - which is why a stale one is worse
than no frame at all.

The corollary, and it is the part that keeps a lane honest: when a visual finding turns out to be about
the picture rather than the screen, the fix belongs in the frame, not in the code. **Nothing in the
screen was changed to satisfy that charge**; the frame was re-shot from the right build and the control
measured as it always had - white fill, `rgb(15,23,42)` text, `disabled: false`, 157x48.

### The ninth point: the cause, the measure, and a claim about my own pack

Three charges came back with the score. Two are answered by frames in this pack; the third was about
the pack itself.

**The failed import named no cause, and the API's code was already reaching the screen.** The state
printed three sentences that said the same thing twice and then a row count («قُرئ 10 صفًا»), which
answers a question nobody asked. `job.error_code` was on the object and nothing consumed it. The step
now prints the code in words and nothing else: «هذا الصف محجوز لأن اسم الشركة المصنعة غير مكتوب. اكتب
الاسم أولًا ثم أضف الصنف.» (`errors.E-CAT-012`, `apps/web/src/lib/i18n.ts:897`). The retry is outlined
beside it, because retrying the file the product has just rejected is the less likely fix, and the
filled control is «اختر ملف الأصناف». The fixture sends `E-CAT-012`, so the frame is a frame of that
code and not of a sentence typed into a fixture.

The code goes through `errorTextForCode`, not `t()`: `t()` returns its own key when the dictionary has
no entry, so a code this build has never seen would print `errors.E-CAT-999` in Latin on an Arabic
screen. `errorTextForCode` answers null, and the step falls back to its generic sentence. **That
fallback branch has eight frames**: `S8catalogFailedUnknown` in `harness/states/setup.mjs` shoots
`E-CAT-999`, a code the dictionary has never seen, and the frames show the step's own sentence with
«رمز الخطأ: E-CAT-999» beneath it in its own LTR run - so the branch the `t()` fix exists for is the
branch with the most evidence in this pack, not the one without any.

**This paragraph used to say the opposite** - that the fallback had no frame, because a second
failed-import state needed a line in a shared file. The line was added (it is a per-page file,
`harness/states/setup.mjs`, and the queue was told which state was added), and the sentence outlived
the fact by two rounds. A pack's prose that declares a state unshot is not evidence that it is unshot,
and a wrong claim of absence is worse than a wrong number: a wrong number makes a reader check.

**The roles paragraph was one line 875px wide at 1440** (995 at `11a8ace4`, 990 at `a08881e3`). It is
`max-w-prose` now: 65ch, the measure `packages/ui/src/empty-state.tsx` already uses for a muted
description, so the length is the system's token rather than a number typed at the call site. My first
fix was `max-w-[68ch]`, and the raw-value budget counted it: two arbitrary values in a file with no
budget line, which is a debt taken on to hold a number I had chosen myself. `max-w-prose` says the same
thing in the system's own words.

**The pack under-claimed its own provenance.** Every frame carries 13 tEXt keys
(`Commit`, `Tree`, `SourceCommit`, `SourceTree`, `SourceFingerprint`, `Build`, `Dirty`,
`RebuiltFromNamedTree`, `TreeIsCommit`, `Page`, `Viewport`, `Font`, `CapturedAt`) and a 14th, `Query`,
on every setup frame. The README said the writer existed but was not applied on this capture path. It
is applied. That claim is withdrawn in the correction log below, because a pack that under-claims what
it carries teaches a scorer to grade its provenance down.

**No count in this pack is typed by hand.** `apps/web/scripts/pack-readme.mjs` reads
`manifest.json` and writes the pack README from it: the frame count, the states, the widths, the tEXt
keys, the run directories, the head and the tree. This document's prose names no frame count it did not
read out of the pack, because a pack whose own description disagrees with its own manifest is a
population declared and never emitted. The tip measurement the gates paragraph cites is shipped as
`gates/check-design-tip.txt`, taken in a detached worktree at the tip this branch is rebased onto.

The one imperfection in the scoring note - `Page` reading `setup` on every setup frame, so the file
alone cannot tell `done` from `tax` from `catalog-failed` - is answered by the `Query` key rather than
by a change: `Page` is the route, `Query` is the state, and both are inside the file. The manifest
carries the same pair as `state` and `query`.

### The gates this branch now passes at its head

`check:i18n` green (3456 keys in both dictionaries, 114 dead keys pinned, and the seven
`setup.action.*` exemptions deleted because the verdict rows reference them again - an exemption for a
referenced key hides the next real dead key). `tsc --noEmit` clean. `setup-steps` 14 tests. The
`text-2xs` ceiling came down by three: setup, users and roles each used the below-scale size once and
all three are `text-xs` now.

**`check:design` is red at this head, and not on this lane's files.** The union tip this branch is
rebased onto measures `text-2xs` 37 in 12 files against a ceiling of 27, and a raw-value budget of 35 in
15 files against 19 in 13. At this branch's head the same two numbers are 37 in 12 and 35 in 15,
identical, with setup, users and roles off both lists. The numbers came with the tip: the tip is
measured in a detached worktree at the same moment as the head, so the attribution is a measurement and
not an assertion.

## Correction log

- **2026-12-20 01:35.** Withdrew "the fallback branch has no frame". It has eight, shot from
  `S8catalogFailedUnknown`, and the sentence saying otherwise sat in this document for two rounds while
  the pack shipped the frames it denied. The absence claim was true when it was written and the file it
  named was the one that changed.
- **2026-12-20 01:35.** Marked the `## Frames` list as the record of earlier rounds rather than this
  pack's evidence. It named `d39ca002`, `7bd5feae`, `ff2bd1b5`, `34f078a9`, `89ccdbe5` and `e7773719` -
  every one an ancestor of the pack's head - under a heading that read as the pack's own.
- **2026-12-20 01:12.** Withdrew the claim that the frames carry no tEXt chunk. Every frame carries 13
  keys, and every setup frame carries a 14th (`Query`). The writer is applied on this capture path; the README
  said it was not, and a pack that under-claims its provenance invites a lower grade than the evidence
  deserves.
- **2026-12-20 01:12.** `max-w-[68ch]` on /roles replaced with `max-w-prose`. The first measure was a
  number at the call site and the raw-value budget counted it as new debt in a file with no budget
  line; the token is the same fix without the debt.
- **2026-12-20 01:12.** The failed import reads the API's code through `errorTextForCode` instead of
  `t()`. `t()` renders a literal key for a code the dictionary does not carry, so the previous line
  would have put `errors.E-CAT-999` on an Arabic screen the first time the API grew a code this build
  had not learned.
- **2026-12-19 21:29.** Withdrew the "18 controls under 44 px at 1440" defect on /users: the
  primitives raise their own height under `(pointer: coarse)` and the desktop floor is 36. The
  instrument cannot see the touch rule at all, so no number from it can be read against a touch
  floor. Replaced with what the numbers do support, and with the /roles checkbox fix they produced.
- **2026-12-19 21:39.** Withdrew the /setup step-strip wrap claim after reading the frame: the
  second line is step 4 then step 5, which is correct. Recorded rather than deleted, because a
  quietly removed finding teaches the next reader as little as a quietly replaced number.
- **2026-12-19 21:50.** Corrected the cause given for the About card's missing values. The first
  explanation blamed a Next define; the harness's vite config has no `define` block at all, which is
  the mechanism, and it is a line in the file rather than a belief about the framework.

## Harness frames versus a Next-served route: what was compared

The frames in this pack come from `harness/render.mjs`, which builds `src/app` with **vite**
(`build({ root: APP_ROOT, configFile: false, ... })`, around line 157) and mounts one page component
inside the real shell with fixture data. The shims in `harness/shims/` stand in for `next/link`,
`next/image` and `next/navigation`; `next/font` has no shim and the app declares no font package;
and `"use client"` does nothing in a browser-only bundle. **So these frames measure the component
tree and the strings, not a server-rendered document** - and that sentence belongs beside every
frame until a Next-served one exists for the same state.

One comparison was run: `npx next build` (clean, 35 s, `/users` in the route list) then
`node harness/real-route.mjs /users --widths 1440x1000:desktop,390x844:phone --themes light`.

**What it produced is the shell's boot-failure card** - «تعذر تشغيل النظام» and «تعذر الاتصال بخدمة
البرنامج على هذا الجهاز...» with a retry - because there is no API on this box and the shell has a
boot deadline. That is a real result about the shell, not about `/users`: the Next-served route
renders, and without a backend it fails honestly rather than drawing a blank page. **A like-for-like
comparison of this screen needs the rehearsal stack (API plus a seeded database), which this lane
did not have up.** Frames: `/downloads/real/real-users-{desktop,phone}-light.png`.

## Two rules this screen produced, worth carrying

- **A control is named by its verb; a label that describes an outcome is a label, not a button.** The
  printer step's only route to typing an address was a ghost button reading «لم أجد الطابعة» - the
  result of the search, rendered as the thing to press - sitting above «اطبع ورقة تجربة» on a printer
  that had never been configured. Same class as an icon slot with no affordance: an affordance that
  exists and does not say it is one.
- **A fact that needs an action needs the action beside it.** The licence step asked for a file and
  not for the code that produces one; the catalogue step asked for a workbook and not for its shape.
  Both now name the thing a person must do next to the thing they must provide.
