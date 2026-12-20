# Render harness

Renders a real page from `src/` with fixture data and captures it: two widths,
two themes, no browser open, no database, no product build, no network.

    node harness/render.mjs          # writes /downloads/page-{desktop,narrow}-{light,dark}.png

Why it exists: a page conversion for the dark theme could not be seen before it
was called done, so "reviewed in both themes" was a claim with no evidence
behind it. This is the evidence. It found its first real defect on the first run:
the shared Card in `packages/ui` still paints `bg-white`, so every converted page
keeps white cards in dark mode.

How it works, and why each part is what it is:

- `entry.tsx` mounts one page inside the same QueryClient the app uses and
  replaces `window.fetch` with a fixture table (`fixtures.ts`). An unknown path
  answers an empty envelope, so a page shows its empty state instead of hanging.
- `shims/` stands in for the three Next modules a page imports (link, image,
  navigation). They are not behaviour: they are the router the harness has not got.
- The bundle is built by the repo's own vite with `format: 'iife'`, because a
  module script cannot load over `file://` and a page that silently fails to run
  is the false confidence this harness exists to remove.
- Chrome headless screenshots each variant after a virtual-time budget, so
  react-query has resolved and the page has painted.

Fixtures are invented, never his data. Nothing here needs his machine, his
connection, or a build he has to approve.

## An error branch is `QueryError`, not a retry you wrote yourself

`src/components/query-error.tsx` is the one place that decides whether an error gets a retry, and
the rule is not "always show one". A permission refusal (`E-AUTH-002`, `E-DDI-003`) answers the
same way however many times it is asked, so it renders the explanation and **no control**: a
button whose only outcome is the same refusal turns a boundary into a loop, and the user presses
it instead of asking someone who can grant the permission. Every other error - a mutation, a
timeout, an unreachable local service - keeps its retry, because a second attempt can genuinely
land.

The shape is six lines and carries no copy of its own:

    {query.isError ? (
      <QueryError error={query.error} onRetry={() => void query.refetch()} />
    ) : rows.length === 0 ? (
      ...
    ) : (
      ...
    )}

What the user reads lives in the dictionary (`common.no_permission_title`,
`common.no_permission_body`, `common.retry`), so a refusal says the next step in one sentence:
«هذه الشاشة تحتاج صلاحية لا يملكها حسابك. اطلب من المالك أو المدير منحها لك. إعادة المحاولة لن
تغيّر النتيجة.»

A screen that returns an error branch also keeps its page chrome. A refusal that renders a bare
centred paragraph - no `PageHeader`, no title - leaves a cashier with a message and no sign of
which screen refused them, which is the same stranded state as a spinner that never resolves.

### The primitive wants a subject, not a sentence

`QueryError` takes **the thing that failed**, as a dictionary key the screen supplies, and renders
«تعذر تحميل <الشيء>» around it. It does not own a sentence like «تعذر إتمام العملية», because that
sentence is the same on every screen and leaves the reader to work out which operation it means:
on the stock list the list is missing, on shortages something else is, and the words are identical.

    <QueryError subject="inventory.list" error={q.error} onRetry={...} />   // تعذر تحميل قائمة المخزون

The shared half stays shared - the cause, the retry, the chrome rule above - and the noun comes
from the screen, which is the only thing that knows what it was doing. The stock lane's
«تعذر تحميل قائمة المخزون» is the reference wording.

Where a retry IS right, say so on the line above it (`// retry-ok: mutation`,
`// retry-ok: timeout`), because the next pass converts hand-rolled branches to this component and
needs to know which ones to leave alone. Three screens are converted and are the reference:
`app/(app)/settings/page.tsx`, `app/(app)/settings/branches/page.tsx`, `app/(app)/roles/page.tsx`.
Seventeen still hand-roll theirs (a `common.retry` inside an `isError` branch); that conversion is
per-screen work for the lanes that own them, not a sweep.

**If you are capturing for a review, a round log or a blind comparison, read
[CONTRACT.md](./CONTRACT.md) first.** It states how to invoke the harness, what the corner stamp
guarantees, and what a pair must hold constant for a verdict to mean anything.

## Three ways a state can render and prove nothing

Learned building the POS branch-switch pair on 2026-12-20, each costing one run.

**A fixture answering on a path the app never calls.** The POS branch picker reads
`/api/v1/inventory/branches`, not `/api/v1/branches`; the first version of the two-branch
fixture answered the second, the select still had one option, and the state rendered a
screen with nothing to switch to. Before a fixture is believed, grep the client for the path
it actually calls - `listInventoryBranches` is the function, `/api/v1/inventory/branches` is
the string, and only one of them is what the browser asks for.

**A fixture with one instance of the thing under test.** The shared branch fixture had a
single branch, so a defect that only appears when you switch branch had no frame: not a gap
in the harness, a gap in the fixture. A fixture that cannot express the transition cannot
prove anything about it, and the fix is an axis (`branch-keep` / `branch-switch`), not a new
screenshot.

**A state that looks for the key's name.** The stock-settings dialog's trigger is
`inventory.stock_settings` to a developer and «ضبط الحدود والرف» on the screen; a state written
from the key finds no button and then asserts against a page with no dialog on it, which reads
as a product defect and is not one. The label a driver must click is the rendered one - read it
off a probe, or put it beside the fixture, and never from the key.

**A state driven by `setTimeout`.** The branch-switch state depends on three async events -
the scan box mounting, the debounced search answering, the list rendering - and fixed delays
lost the race twice in opposite directions: at 120ms the input was not mounted at one width,
and at another the capture landed between the switch and the re-fetch and photographed a
legitimately empty list. **Poll on the observable** (`waitFor(() => document.querySelector(sel))`)
and fire each step when the previous step's result is actually there. A timeout is a guess
about how long React takes, and it is wrong at a different width each time.

## When a frame and an assertion disagree, the frame is the evidence

The POS drawer gate, 2026-12-20. `S-drawer-gate-error` was written to prove the refusal sentence is in a
live region, and the assertion passed at 390 and at 1440: `{ok:true, len:95, inDialog:true}`. The 390
frame showed no dialog at all. The assertion reads the DOM, and the DOM had the dialog - inside a
`display:none` subtree, because the page hid the gate with `max-sm:hidden` on a wrapper around the whole
component and `Modal` renders inline rather than through a portal. At 390 with a cart the cashier pressed
«افتح الوردية» and nothing happened: no dialog, no sentence, no way out.

**The rule: an assertion proves the DOM, a frame proves the screen. When they disagree, the frame is
right and the assertion is measuring the wrong thing.**

**The corollary, and it is the cheap half: compare `visible` ACROSS ARMS.** That same pack carried
`liveRegions[0].visible: false` at 390 and `true` at 1440, and nobody was comparing the field - a live
region that exists and is invisible is not a state that happened, it is a state that was rendered and
hidden. Read `visible` per arm for anything the state is about, and treat a field that differs between
widths as a finding rather than as noise.

And the cause worth grepping for in its own right: **a wrapper that hides a subtree containing an
overlay.** A `hidden` / `max-sm:hidden` / `sm:hidden` class on an element whose descendants include a
`Modal`, `Dialog`, `Drawer`, `Sheet` or `Popover` kills the overlay whenever it is open. It is only a
defect when the TRIGGER lives outside that wrapper - the control survives, the thing it opens does not.
Measured on `e8c8fff`: four hidden wrappers hold an overlay, all four are Popovers whose trigger is
inside the same wrapper, so the trigger and its content disappear together and there is no dead press.
The drawer gate was the one case with the trigger outside, and it is the one that was broken.

## A control can exist before the state it belongs to does

The first `S-drawer-gate-error` driver clicked `[data-pos-pay]` as soon as it appeared and photographed
a closed dialog. That control is the pay button until the session read answers, and only then does it
become «افتح الوردية»; the click landed on the sale path. **Poll for the observable that proves the state,
not for the control that will act in it** - here `[data-pos-drawer-gate]`, which renders only when
`drawerClosed` is true. The same shape as the branch-switch pair: a control that exists is not a state
that has arrived.

## A state that drives two async steps needs a settle longer than the default

`settle_ms: '2500'` shut the shutter before the refused POST came back, so the frame was the closed
screen while the assertion - which runs AFTER the shutter - read the open one. That is the disagreement
above arriving by a second route, and it is worse because both halves look healthy: a plausible frame,
a green assertion, and neither describes the same moment. A state that types, submits and waits needs a
beat longer than a resting one; `5000` is what this state needed on this box. If a frame and its
assertion could be taken at different times, the frame is the one a reader will believe.

## What a capture pass now also does

Every capture pass ends by running the bidi sweep (`check-bidi.mjs --widths 1440,390`),
and a finding fails the run. The check needs a built bundle and a Chrome, which is why it
is not one of the save-time gates; a capture pass has both already, so the sweep rides
there rather than waiting for someone to type it. `HARNESS_SKIP_BIDI=1` skips it for a
run chasing one layout problem.

### What a sweep's exit code means, and it is not "failed"

`sweep-verdict.mjs` reads a child sweep's exit in one of four ways, and the two that get
confused are the middle pair:

- **pass** - exit 0.
- **RED** - a nonzero exit **with result rows printed**. The sweep ran, measured, and found
  something. That is a fact about the product, not a capture failure, and it does not stop
  the pass.
- **CRASHED** - a nonzero exit **with no rows**. The instrument measured nothing, so there
  is no finding to report; the result is not usable and the pass stops with exit 1.
- **not-run** - it never started, was killed by a signal, or ended without a status. Also
  exit 1.

The row is the evidence that separates a finding from a crash. Read it the other way round
and a real finding gets dismissed as tooling noise while the gate still runs, which is how
a gate stops being a gate without anyone noticing. `src/lib/sweep-verdict.test.ts` pins both
directions.

The sweep's rows go into the run's log, including the ones that say NOT MEASURED. A row
that checked nothing is a fact about coverage, and a log without it reads as coverage the
run does not have. On the current tree 11 of 20 page-width rows are not measured: those
screens render no text node mixing Arabic with Latin letters, and at 390 the catalogue is
one of them because its two Latin columns are hidden below sm.

## Observations from the sweep, not yet decisions

- **The catalogue's Latin secondary name truncates at 1440.** `الاسم التجاري` shows
  "Amoxicillin + Clavulanic a…" and "Paracetamol + Pseudoep…" at the full desktop width.
  It is the same `ClippedText` that lost strengths at 390, doing the same thing one column
  over. Read: this one matters less than the strength defect did, because the Arabic name
  in the identity column already identifies the product and the Latin name is a secondary
  label rather than the field a cashier picks a box by. But it is a truncation on a screen
  with room to spare, and the column has a fixed `w-1/6` while the identity column takes
  what is left, so the width was allocated before the content was known. Whether that is
  worth a change is a decision, not an observation, so it is recorded here and left alone.

## A superseded frame, kept and named (2026-12-16)

The /reports frames captured before 22:23 tonight carry a raw i18n key in the payment-method
breakdown: "reports.method_wallet", at both widths. It was not a product defect. The fixture
listed a payment method 'wallet', which is not in the domain (cash, card, store_credit, credit,
mixed), so the screen correctly had no translation for it and rendered the key.

The fixture is fixed and the frames are re-captured. The old images are not deleted, because a
superseded frame with a note beside it teaches the next reader what to look for, and a silently
replaced one teaches nothing. Anything citing the earlier /reports captures should cite these
instead.

The class this belongs to - a fixture value that is not a real value - appeared four times in one
night: tendered 100 with change 240, payment_method 'bank', readiness status 'ok', and this one.
The first three were caught before their frames were delivered; this one was caught after, which
is the difference between a re-capture and a loss of trust. The guard is the type: `satisfies` on
a fixture entry against its API type makes an out-of-domain value a compile error, and
`npm run check:rawkeys` makes a visible key a failed capture pass.

## The tools that are not gates, and the command for each

Nine files in this directory and `scripts/` are invoked by nothing. A tool with no written command is
invisible to the next person, which is the only thing wrong with six of them. Each line below is the
command, so nobody has to read the file to find out what it wants.

- `node harness/build-ledger.mjs` - builds through vite for the build ledger. It imports vite from a
  hardcoded `/tmp/ui/node_modules` path, so it runs on the box that path exists on and nowhere else.
- `node harness/evaluate.mjs` - reads the live DOM at an exact viewport over CDP and returns every number
  a review round needs. `--dump-dom` will not render narrower than about 500 CSS px, which is why it uses CDP.
- `node harness/measure-pixels.mjs` - measures the pixels rather than the computed style, for the three
  times tonight those disagreed: a contrast pair, a crop, and a box-shadow.
- `node harness/check-real-route.mjs` - serves a page's real route from a clean `next start` build, which is
  the page programme's evidence rule: the frames a review reads come from the real route, not a stage.
- `node harness/shoot-unusable.mjs` - builds once with `HARNESS_BUILD_ONLY=1` and probes the bundle over
  CDP for unusable states.
- `node harness/shot-ledger.mjs` - shoots two widths plus the paid variant as a negative control: the
  no-payments note must disappear when a payment exists.
- `node harness/shelf-csv-download.mjs` - proves the rejected-rows CSV actually arrives in the browser,
  which is a different claim from the handler producing the right bytes. **Needs the live app**; declared
  manual in `tools/design-rules/check-gate-manifest.mjs`.
- `node harness/sweep-nested-reads.mjs` - the static sweep for a nested read on a fetched payload, the
  shape that blanked two screens. **Wired as `check:nested-reads`** against
  `harness/nested-reads.ratchet.json`, which may only go down.
- `node scripts/frames-stamp.mjs <pack-dir>` - stamps a finished pack's frames with their provenance and
  refuses a set where two frames that should differ are the same picture. **Needs a pack directory**;
  declared manual in `tools/design-rules/check-gate-manifest.mjs`. The code it calls is asserted in the
  suite by `check:frames-provenance`, against committed fixtures, so the rule does not depend on a pack
  existing on anybody's machine.

## What the duplicate scan can and cannot see

**A scan whose population is narrower than its claim.** The duplicate rule reads `body *` for elements carrying
their OWN text node, skips `[aria-hidden]`, `svg`, `script` and `style`, and skips zero-size or hidden boxes. **It
does not see: an `input`'s value, `placeholder` text, a `title` attribute, or text painted by a pseudo-element** -
so a chip whose label comes from `::before`, or from an icon font, is invisible to it. Named here rather than
discovered, because the logic of the rule is right and the population is the part that goes blind.

**A duplicate is two copies in one unit, and a declaration names its text and its unit.** A table row, a dialog,
a tab panel, a form, a list item, an article and a section are different units, and the page itself is the unit
when none of those encloses the pair. Two rows of one credit note are two lines; a modal over the row it covers is
one fact on two surfaces; a tab's label and an empty state's button are a place and an action. A declaration
matches the WHOLE rendered string - a substring match let a single Arabic letter exempt every sentence containing
it - and a declaration with no unit exempts nothing, which the run prints every capture:
`duplicate declarations: 1 active, 0 used, 1 matching nothing: ... [NO UNIT - exempts nothing]`.

## What a gate result is about

A gate's result is about the tree it ran on, and nothing else. **A green run on your branch proves nothing
about the tip**, and neither does a green run on a branch you rebased an hour ago - the tip moves while you
work, and the queue merges other lanes into it.

Three lanes lost time to this in one night, in three different costumes: a branch that was clean while the
tip was red, an empty `git diff` that proved a merge had happened when ancestry said it had not, and a
frame shot from a commit nobody could check out from the tip.

So, before a result goes in a report:

- **Run the gate on a checkout of the current tip** when the claim is about the product. Say which commit you
  ran it on, and if it was your branch, say that too.
- **Running it on a branch is legitimate and often right** - proving a fix before it merges is the whole
  point of a branch - but then the sentence is "clean on `<sha>`, which is not the tip", and never "clean".
  The two are different claims and only one of them is about the product a person can clone.
- **After a rebase, the test is an empty diff against the tip - the FILE LIST, not the log**, because a
  rebase can still drop a commit while the log reads clean.
- **A frame names the commit it was shot from**, and if that commit is not on the tip, name the branch.

And the same failure in one more costume: **a print-only page must be captured under print media, or the capture
photographs its absence.** The receipt, `rxprint` and `zreport` have all been in that trap - three surfaces whose
subject is `display:none` on screen, so every earlier capture measured an empty card. The rule is that a pack
says which pages were measured under print media, because the frame is real, the surface is not, and nothing in
the picture says so.

And for a gate rather than a state: **a gate that finds N of a kind prints all N, in one run, with the count on
the first line.** `check:i18n` reported orphaned dictionary keys one at a time and `check:dynamic-keys` printed
forty of a hundred and three, so both manufacture the impression of a moving target: a lane fixes the reported
one, re-runs, sees a new one, and concludes it is chasing a defect that moves rather than one cause it has not
been told the whole of. A sample with a count is a report; a sample without one is a rumour.

## States that look wired and prove nothing

A state that renders, asserts and passes can still be proving nothing. Three ways it happens, all measured:

- **A fixture must answer the path the app actually calls.** `/api/v1/inventory/branches` is the POS picker's
  real path; `/api/v1/branches` is not. A fixture on the wrong path answers a question nobody asked, and the
  state renders, asserts and proves nothing. Copy the path from the call site, never from memory.
- **A state that depends on more than one async event is polled on the observable, never timed.** Fixed delays
  lost the race in both directions: a scan box that was not mounted at 120ms, and a capture that landed
  between a switch and its re-fetch and photographed a legitimately empty list. The second is the dangerous
  one - the frame passed because the page really was empty, and the emptiness was the bug.
- **A fixture with one instance of the thing under test cannot express the test.** The shared branch fixture
  had a single branch, so there was nothing to switch to and the branch-switch defect had no frame at all.
  If the defect is about changing something, the fixture needs at least two of it.

- **A fixture built to demonstrate a refusal can hide the primary path.** `fixtures/pos.ts` gives `m4` the
  expired batch and `m5` a quarantined one on purpose, because those two rows are what the shelf sentence
  exists for - and every populated cart in the pack was seeded from one of them, so the pay gate read
  `expired` and drew «دفع» disabled in every frame we ever took. A fixture whose subject is a refusal made the
  control that ends the sale invisible, and the criterion about reach was scored against a button that could
  not be pressed. A payable cart needs a line from a medicine the fixture can sell (`m1`).

**A measurement's population is part of its claim, and the word is where it goes wrong.** The same defect has
arrived three times in one night, each time wearing a different coat: a target-size gate that counted `small`
and `clipped` controls in one number; a pack verifier that read the shooter's key map and called it the list of
declared states; and a pay assertion that took the maximum over every control in the row, including the
control it was measuring, so `payArea >= max` was true by construction and could never fail (13,115 against
13,115, while the row's other control is 75x44). Exclude the subject from the comparison set before taking the
max, read the declaration file rather than the convenience map, and split a count before you name it.

And for the gates themselves: **a gate that finds N of a kind must print all N.** A gate that prints one
orphaned key, or forty of a hundred and three, makes a lane fixing the reported one and re-running see a new
one - and conclude it is chasing a moving defect rather than one cause. If a gate you own prints a sample and
stops, that is a gate that manufactures the impression of a moving target.
