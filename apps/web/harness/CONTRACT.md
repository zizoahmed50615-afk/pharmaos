# The harness contract

Whoever captures a screen for a review, a round log or a blind comparison uses this harness and
is bound by what follows. The rules are here because each one was learned by getting it wrong.

Owner: the design-system lane. Ask it before changing the harness. A shared-component change that
a capture reveals is a design-system change and goes through the hill climb like any other; it is
not a favour, and it is not "just for this round".

## Running it

    node harness/render.mjs                    # default page, both widths, both themes
    npm run check:bidi                         # bidi sweep alone
    npm run check:rawkeys                      # visible-i18n-key sweep alone

The bundle is built by the repo's own vite; nothing else needs to be running. Chrome must be
installed. Nothing touches the network, the database or the user's machine.

### Measure without a capture: build once, probe many times

A full `render.mjs` run is one command that builds, serves, launches Chrome and writes frames, and
that is four slow things inside one timeout. On 2026-12-18 a 320 capture was killed by a
120-second command limit twice, and the fix was the fix, not a longer timeout: the verification
could not run, so nothing could be claimed.

Split it. `HARNESS_BUILD_ONLY=1 node harness/render.mjs` rebuilds the bundle and writes
`/tmp/harness/dist/page.html` with no captures, which is 2 seconds once vite's cache is warm. A
short CDP script then loads that bundle at any width, evaluates a probe and returns numbers, which
is about 10 seconds for one width and 15 for five. The same script can call `Page.captureScreenshot`,
so the frame and the geometry come from the same load and cannot disagree.

What this buys is not speed for its own sake: it is a measurement of a population. A probe can walk
every element in a bar, every heading in a table or every tab in a strip and answer with numbers,
where a screenshot answers with what a person notices. The frame is the evidence for what a person
sees; the probe is the evidence for what the page did.

Two warnings, both learned the same night:

- **Name the population in the probe, not the thing you suspect.** A sweep of "every button's
  offsetWidth against its scrollWidth" reports 0 clipped for an icon-only control, because an icon
  has no text to clip. Measure every element that carries text, and every control that does not,
  and say which is which in the output.
- **A probe that returns the same number at five settings has measured one thing five times.**
  Check that the inputs actually moved (two widths, two offsets, two values) before believing a
  spread.

### Inputs that select a state

| variable                                                                            | meaning                                                                                                                                                                                                                                    |
| ----------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `HARNESS_PAGE`                                                                      | which page to mount: home, notifications, inventory, reports, settings, pos, returns, catalog, design, cashier, compliance, exchange, finance, tills, receivables, setup, purchases, receipt, roles, users, devices, health, alerts, about |
| `HARNESS_WIDTHS`                                                                    | `width:height:label`, comma separated. e.g. `1440:1000:desktop,390:844:narrow`                                                                                                                                                             |
| `HARNESS_THEMES`                                                                    | `light,dark` (default both)                                                                                                                                                                                                                |
| `HARNESS_OPEN`                                                                      | a driven in-page state: parked, customer, results, deleted, scanfail, alternatives, drawer, palette, fullscreen, exchange, exchange-result                                                                                                 |
| `HARNESS_CART`                                                                      | POS cart state: payable, tight, multiunit, heavy, rxmissing                                                                                                                                                                                |
| `HARNESS_QUERY`, `HARNESS_ROLE`, `HARNESS_SCROLL`, `HARNESS_STATE`, `HARNESS_ROUTE` | search term, role, scroll offset, named state, router route                                                                                                                                                                                |
| `HARNESS_SETTLE_MS`                                                                 | how long to wait before the shutter, for a state filled in steps                                                                                                                                                                           |
| `HARNESS_PROBE`                                                                     | a JS expression evaluated before the capture, its result printed                                                                                                                                                                           |
| `HARNESS_PACK`                                                                      | directory to write a measurement pack per frame                                                                                                                                                                                            |
| `HARNESS_ALLOW_DIRTY`                                                               | allow a pack from a tree that is not a clean checkout                                                                                                                                                                                      |
| `HARNESS_PAIR`, `HARNESS_FRAME`, `HARNESS_PAIR_TIME`                                | the capture's identity in the stamp (see below)                                                                                                                                                                                            |
| `HARNESS_NO_STAMP`                                                                  | draw no stamp at all                                                                                                                                                                                                                       |

### Bundle freshness and provenance

Before the writer opens Chrome, it compares the newest relevant source (web app, harness entry, UI and shared packages) to the oldest page asset it will load: `page.html`, `app.css`, and every emitted asset. Rewriting `page.html` cannot make an old JS bundle fresh. `HARNESS_SKIP_BUILD=1` reuses the existing CSS and still runs the check; stale assets refuse capture with exit 2 and no frame is written.

A fresh render writes `build.json` before any capture. Its `buildId` is a SHA-256 digest of the emitted CSS/JS artifact paths and bytes; `app.css` also carries a source-fingerprint marker stamped when it is compiled, and provenance checks that marker against the current source tree before capture or reuse. The byte hash proves which artifact bytes were captured, while Git's `SourceCommit` and `SourceTree` identify the source tree those bytes came from. A hash alone cannot establish that a fresh JS bundle and wrapper were not paired with CSS from another tree. When Git metadata exists, provenance records the full source commit and Git tree plus source dirty state and a source fingerprint. The pack and PNG tEXt record build ID, source commit/tree, source fingerprint and whether the build matches the named source tree. PNG tEXt also carries `BaseTree` when a lane needs to name its branch point separately from the current source commit.

### What `Tree` means, in the pixels and in the sidecar

A field called `Tree` holds a **tree** or it is **empty**. It never holds a commit. Until 2026-12-19 it fell back to the commit in both places, so packs carried `Tree=d2be08fbe505` beside `SourceTree=6f82fa77...` - two different values under names a reader had no way to tell apart - and a tree forwarded to four seats was rejected by the two that checked, because the frames carried one commit and the sidecars carried another.

Both writers now carry the same pair: `Tree` is the named tree label when the capture was given one, else the bundle's own `sourceTree`, else empty; and `TreeIsCommit` / `treeIsCommit` says whether the fallback was taken, so a reader can tell "no tree was named" from "the tree is unknown". A pack that reads `Tree` without reading the flag is reading half the fact.

Three packs shot before this change carry the old shape and will read as pre-fix. That is expected and it is why the flag exists rather than a silent default.

### What `commit` means, and when it changed

`commit` in a sidecar means **the commit this build was made from**. Until 2026-12-19 it meant **the HEAD when the shutter was pressed**, which is the same thing only when nothing was committed between the build and the shoot.

They were not the same on the stores pack: the build was made at `9a731e05` and the frames were stamped `fd50a866`. Two seats then disagreed about 4 versus 11 frames of provenance, and both were right about their own pack - the disagreement was about a field whose meaning nobody had written down.

So a sidecar now carries three fields, and they answer three questions:

| field                    | question                                                                                                           |
| ------------------------ | ------------------------------------------------------------------------------------------------------------------ |
| `commit`                 | which commit was this build made from                                                                              |
| `treeAtShoot`            | what was HEAD when the shutter was pressed                                                                         |
| `commitDiffersFromBuild` | do those two differ (prefix comparison, because a full sha and a short sha compared with `!==` fire on every pack) |

**A pack must be read against the contract in force when it was shot.** A pack shot before 2026-12-19 has a `commit` that answers the second question, and it is not wrong - it is answering a different one. Oldest-first reading is exactly where this gets misread, so the date is part of the record.

**Which field to trust: the `BUILD_ID`.** It is the only thing that proves a pack shows one product, and it was identical across all 33 frames of the stores pack while the stamp disagreed. The stamp could only fail to contradict the build id; it could never confirm it.

### What a verification column means

`V` means **Verified = rendered**: the fact was seen in a frame at that width. It does not mean the fact is true, and it does not mean the reader can find it - a fact can be rendered and still be below the fold, inside a collapsed row, or off-screen at that width. So a verification column is paired with a second column saying whether the fact is **inside the first frame** at that width, because "68 Verified" must not read as "68 seen". This is the same rule as the denominator rule for gates: the number that makes a green mean something is how many subjects were actually in front of the reader.

The build stamp also records `commit`, `tree`, `dirty`, `builtAt`, and a content-derived `renderVersion`. `check-target-size` reads that stamp once and prints the runner commit/tree and harness version before its measurement rows. If `build.json` is absent or lacks the Git/version fields, it prints `harness bundle: not stamped` with the reason; an unstamped copy is not mistaken for a stamped one.

`npm run check:bundle-fresh` includes a negative control with stale JS and a wrapper rewritten later than the stale asset; it must refuse, where a wrapper-only check would pass. It also proves that fresh JS and wrapper cannot bless a stylesheet stamped for another source tree, even when all artifact timestamps are fresh. `npm run check:pack-text` verifies full `bodyText` against the live page and requires length plus a truncation flag on every preview prefix. `check:capture-mode` uses the same freshness guard; its case D reads the actual document fit and CSS content metrics before calling the unsafe shutter, and says NOT MEASURED rather than a finding when the fit precondition is false.

Historical case-D red, Dec 19 2026: the release lane reports `page.html` and `app.css` timestamps at 18:29:06 and identifies their build source as `a36445bf`; the failing check ran at 18:49:26 on `20fed8d2`. The saved bundle directory contained no `build.json`, so that source identity did not travel with the artifact. The D output also omitted `scrollHeight`, `clientHeight`, and `cssContentSize`. Its h1 and first content edges shifted 8px, but the old artifact cannot establish whether D's “document fits” premise held. The release lane traced it to a bundle 5 commits behind the code under test; treat this historical red as stale-bundle evidence, not a product finding. New runs refuse stale assets and record the D precondition.

### What runs on every capture pass

Two sweeps ride the end of every pass, and **a finding exits the run non-zero**:

- `check-bidi.mjs` - a mixed Arabic/Latin line whose runs paint on the wrong side, or a mostly
  Arabic line laid out LTR. It prints NOT MEASURED for a page with nothing to look at, because a
  zero that means "there was nothing there" reads as a pass and is not one.
- `check-raw-keys.mjs` - any visible token shaped like an i18n key. A key on screen means a value
  reached a screen the copy has no entry for, which is what an out-of-domain fixture value
  produces.

`HARNESS_SKIP_BIDI=1` and `HARNESS_SKIP_RAWKEYS=1` exist for a run chasing one layout problem.
Using them for evidence means the evidence does not carry the sweeps, and the log will say so.

### Two states cost a run each until they were given their own time

Both on the audit screen, both measured on 2026-12-20, and both read as "the state is broken" to
whoever hits them next unless the numbers are written down.

- **A7reach needs more than 55 seconds.** It drives three controls in order - the chain check, then
  the seq opener the verdict hands over, then the details toggle - and each waits for the previous
  one's result before the next fires. At `timeout 55` the run was killed mid-capture (exit 124) and
  wrote no pack; at `timeout 110` it produced all ten arms and passed. The drive is right and the
  clock was wrong: a state that clicks three times is not a state that clicks once.
- **A9scrolled declares `settle_ms: '3500'` for a reason.** Its drive fires at 1,600ms and the
  default settle is 1,500, so without its own beat the state is judged before the scroll it exists
  to prove has run - and it reports "the drive did not run" on a page that was about to run it. The
  same shape as the audit period-empty state, which needs 3,000ms for the same reason.

A capture pass that gives every state one timeout is measuring its own patience. Where a state
declares its own beat, that is the state saying how long it takes; where it does not, and the
state drives more than one control, the timeout is the thing to raise before the state is blamed.

## The stamp

Every frame carries a strip in the corner: pair id, frame id, a random nonce, the pair's time, and
the commit with a `+dirty` marker if the tree was not clean.

It guarantees three things:

1. **Distinct bytes.** Two captures are never the same file, even of the same state. Three
   captures of one baseline were once byte-identical, which let a reader deduce a pair's mapping
   by comparing hashes. That is what the nonce is for.
2. **Provenance.** A frame can be traced to a commit and a round. A frame from a dirty tree says
   `+dirty`, and round evidence refuses to be written from one unless that is deliberate.
3. **No ordering.** The stamp carries the pair's time, not the capture's. A reader can tell two
   frames apart; a reader cannot tell which was taken first. Do not add a per-frame timestamp:
   candidates are captured after their baselines, so it would hand the answer away.

The strip is a fixed overlay: two captures of the same state are pixel-identical above it,
measured (bbox empty, 0 pixels changed). If a change makes the stamp overlap content, the stamp is
wrong, not the screen.

## What a blind pair must hold constant

A verdict is only worth what the pair controls. For a pair to mean anything:

- same page, same state (every driving input above), same width, same height, same theme, same
  settle, same capture mode;
- **one change**, on one element. Two changes in a pair makes the verdict unattributable, and an
  unattributable verdict is not a weaker result, it is not a result;
- in a round of several pairs, every pair shares the same baseline, and no two pairs touch the
  same element;
- the pixel difference between the two frames is recorded, stamp excluded, so a reader can see
  the change was real;
- one pair per message. Batching pairs lets a reader compare hashes across them.

The judge must never be told which frame carries the change, nor what the change is, nor which
aspect the pair is testing. Naming the aspect narrows it for whoever reads the message.

## The five checks, and what a zero means

Each is a command, each exits non-zero when it fires, and each prints one row per page and width.

| command               | what it measures                                               | what a zero means                                                                                                                                                  |
| --------------------- | -------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `npm run check:icons` | every icon-and-label pair, and which side the icon sits on     | a pair count of zero prints NOT MEASURED with the reason: the shell collapses its navigation below the desktop breakpoint, so a 390 row with no pairs says nothing |
| `npm run check:bidi`  | mixed Arabic/Latin lines, and mostly-Arabic lines laid out LTR | zero runs checked is NOT MEASURED, not a pass                                                                                                                      |

### A gate's message is not its guard

`process.exit(failures > 0 ? 1 : 0)` printed "22 not measured" and "a not-measured row refuses the
gate" and then exited 0. The refusal lived in the exit expression, not in the sentence, so a reader who
finds the refusal message in a log has no evidence that anything refused - and the release lane proved
it by restoring the old exit line and watching the gate pass while still printing the refusal.

So: for every gate, the test that proves it refuses must assert the EXIT CODE. A test that greps stdout
for "not measured" passes on the mutant, and the mutant is what will happen in six months when somebody
tidies the exit logic.

### What counts as a state, and what a capture pass means

- A page's states are the states that show something. A state that cannot measure is either a red or a
  declared exclusion; it does not belong in a list of states.
- TWO DECLARED STATES THAT MEASURE IDENTICALLY DID NOT BOTH HAPPEN, unless a person declares the pair
  with a reason in the gate file. The signature is the page's own visible text, not a count. This rule
  found the settings tamper states rendering the default card three times, and five pos states that were
  the cart under five names.
- A capture pass is evidence about the frames; a red gate is evidence about the product. `render` carries
  a red sweep and names it in one line at the end of every pass; a sweep that did NOT RUN is still fatal.
- A gate names its unit of measurement - node, line, element, viewport - and carries a plant that
  changes the unit without changing the screen.
  | `npm run check:rawkeys` | any visible token shaped like an i18n key | zero text nodes is NOT MEASURED |
  | `npm run check:text` | page text assertions against an allow-list | a page it did not reach is a gap in the row, not a clean row |
  | `node harness/check-capture-mode.mjs` | whether a capture moved the page it captured | it runs its own negative control: the unsafe capture path must move the page, or the check cannot be proved and does not pass |

The rule behind all five: **a zero with a reason is information; a zero without one is a claim.**
Any row that measured nothing says so in words, and a report carrying such a row must repeat the
words rather than summarise it as clean.

**A round that finds nothing reports zero, in those words.** "No findings" is never left to be
inferred from a silent message, because a silent message is indistinguishable from a round that
did not run. Say which checks ran, on which pages and widths, and say zero.

## Two frames with a declared relation

A change meant to alter one element that produces a byte-identical frame did not land, whatever the diff says. The
POS lane found its dropped `calc()` that way: `lg:h-[calc(100%-var(--pos-bar-reserve))]` came back as 147,593 bytes
before and after the change, because CSS requires whitespace around the operator, Tailwind emits an arbitrary value
verbatim, and nothing else in the programme reads rendered output.

The other direction matters as much and nothing tested it: two frames that must look the SAME prove a change did not
leak into a screen it was not about. `identical` also covers the harness itself - the same state shot twice must be
byte-identical, or a difference between two states means nothing at all.

So `harness/frame-pairs.json` declares pairs and the relation each must hold:

```json
{
  "a": "",
  "b": "ddi-blocked",
  "relation": "differ",
  "why": "a state that answers the interaction check with a 500 must not photograph as the resting cart"
}
```

`relation` is `identical` or `differ`. `node harness/check-frame-pairs.mjs --shoot` shoots each state named by a pair
and compares the bytes; without `--shoot` it reads frames already in `--dir`. Exit 0 PASS, 1 FAIL, 2 NOT RUN (a frame
in a pair is missing) - and NOT RUN is the outcome for a pair nobody has shot, because a pair that was never compared
is not a pair that held.

Measured 2026-12-19 on the tree at `00bbc592`, pos at 390 light:

```
PASS identical: "(default)" vs "(default)"  da236348192a / da236348192a
PASS differ:    "(default)" vs "ddi-blocked"  da236348192a / 8bc517016eb8
```

A note on what this does NOT prove: identical bytes mean the two frames are the same image. They do not mean the
frame is correct, and two states that both fail to render would compare identical and pass. That is why a state also
declares an assertion - the assertion says the frame shows the state, and the byte comparison says two frames differ
or agree.

## Adding a page or a state

1. `harness/entry.tsx`: add the page to `PAGES`, or a driver for an in-page state. A driver does
   what a person does, in order, each step waiting for the one before it.
2. `harness/fixtures.ts`: add the entries the page reads, and type each one with
   `satisfies { success: true; data: ApiType }` using the API's own type. This is not tidiness: a
   fixture value outside the domain - `payment_method: 'bank'`, readiness `'ok'`, a reports method
   `'wallet'` - renders a raw i18n key and produces a frame that shows the product failing when it
   has not.
3. If the page shows money or a total, add an arithmetic test beside it before capturing anything.
   The fixture's numbers must be derived from each other, and the test must fail when one of them
   changes alone.

## What not to do

- Do not capture round evidence from a dirty tree without saying so.
- Do not edit the harness to make a frame look right. If the harness is wrong, fix the harness and
  say what was wrong.
- Do not manufacture a difference between two frames to make a pair look rigorous.
- Do not report a frame as evidence of a screen you did not reach. A NOT MEASURED row is a fact
  about coverage; a silent zero is a claim.

## A gate that fails on correct work is as expensive as one that passes on broken work

Both directions cost the same, and both are documented here with numbers rather than as advice.

- **Passing on broken work:** nine check files that nothing invoked, a gate that read its own comment, a
  probe that measured a stale bundle. Each one reported green over a defect.
- **Failing on correct work:** the bidi sweep invented six findings from a wrapped token and treated a token
  as one visual line; `check-raw-keys` would have reported 32 findings on the roles page, every one of them a
  permission code printed deliberately inside `<code dir="ltr">` so a support conversation is possible.

A red that is wrong teaches the next person to skim the output, and the next real red goes with it. So when a
sweep meets correct work, the rule changes, not the page: the bidi rule compares characters within one visual
line, and the raw-key rule skips text inside a `<code>` element because that element is the product saying
"this is a literal".

And a population written by hand will always miss the page someone added - most reliably the screens nobody
photographs. Where a comparison of two lists can answer the question without a browser, prefer it.

## A gate must print the row it failed on, and the reason it prints must be the reason it means

Three forms of the same defect turned up on 18-19 December, and the second is the worst because it survives a
reader who checks.

1. **Printing nothing.** The gate runner built a row's tail with `??` on a possibly-empty string, so a gate that
   wrote its refusal to stderr rendered as a blank red row. Four "red gates" that night were a missing script
   name in the wrong package.json. A failing row that says nothing is not a verdict.
2. **Printing a finding it invented.** `check-i18n`'s `keysOf()` ended a dictionary on `/^ {2}\},/` - a brace
   with a trailing comma - so the `en` block ran past the end of the data into the module below it and turned
   `${localized}` into a token on the last entry. The Arabic was correct and the gate reported a mismatch it had
   made up.
3. **Printing a true-looking sentence about the wrong thing.** `check:failure-states` said a page "asked for:
   nothing" when it in fact fetches on mount and gates on a branch selection the fixture never makes. One
   sentence describes a fixture gap; the other describes an unwired product. Only one of them is true.

So: a red row names its file, its row and its finding. A reason that could be misread as a product defect when it
is a harness gap is a false report, and false reports cost exactly what missed defects cost - the next reader
stops checking.

## An exemption rule that can exempt everything is not a rule, it is a mute button

The model/migration checker (`tools/design-rules/check-models-match-migrations.mjs`) exempts columns the database
writes itself, by kind and never by name. Its first version of the trigger rule took every `NEW.<col> :=` assignment
in a migration file and applied it to every table that file created a trigger on. It reported green with **1053
columns exempt** out of 1242 mapped - that is not an exemption, it is a mute button, and it would have passed a real
loss on any table carrying a trigger, which is most of them.

The shape to recognise: an exemption whose scope is "a file" or "the schema" rather than "this table, written by this
function". The fix was to read the function the trigger actually `EXECUTE`s and take only its assignments, which is
1053 -> 149, and every one of the 149 can be pointed at the line that writes it.

Two more from the same file, both worth the pattern:

- **Exempting the word instead of the name.** A free-floating regex for `x ... GENERATED ALWAYS AS` matched `COLUMN`
  in `ADD COLUMN x ... GENERATED`, so all six generated columns still reported as lost while the rule looked right.
  Read the column from the entry it belongs to.
- **Reading one item from a list.** The parser read the first column of a multi-column `ADD` and then, months later,
  of a multi-column `DROP`: `payments` dropped `idempotency_key` and `idempotency_fingerprint` in one statement, and
  the checker reported the second as "on the model and created by no migration". A checker wrong in one direction is
  worse than none, because it teaches people to fix the model.

And the size of the exemption set is a measurement, not a footnote: print it on every run. `6 generated, 149
trigger-maintained` on a green line is how the mute button was found.

## Mobile: one known wrong answer, left in place on purpose

`services/mobile_read.py` answers `MOB_BRANCH_REQUIRED` with the caller's accessible branch list when a
mobile caller has several branches and named none. For a caller with **no branches at all** it returns the
same code with an **empty list**, so the app is told to choose from nothing.

It is the same defect the web had until 2026-12-19 (`E-AUTH-006`, "no branch assigned" instead of "you may
not"), and it is deliberately not fixed yet:

- mobile is out of scope by the owner's decision ("not now"), so nothing on the launch path exercises it;
- changing a mobile-only code path means changing what an app we cannot run tonight will receive, and the
  client's handling of the new code is unverifiable here.

**First thing mobile fixes when it comes back into scope:** a caller with an empty accessible set gets
`NO_BRANCH_ASSIGNED` with `{scope: "branch", branch_id: null, user_id}` - the same refusal, details and
sentence the web now answers - and `MOB_BRANCH_REQUIRED` stays for the several-branches-none-chosen case it
was written for.

## The licence wall, as a table anyone can re-run

Measured at 652c29a5 with the exact function the API's lifespan calls, in `PHARMAOS_ENV=production`:

| trust set handed to `assert_single_trusted_key_in_production` | outcome                                                                  |
| ------------------------------------------------------------- | ------------------------------------------------------------------------ |
| two keys (a planted second kid)                               | REFUSES: "carries 2 key(s) (0badf00d, 0badf00e) in a production process" |
| one key we hold (the dev kid 2b5c2c97)                        | REFUSES: "carries 2b5c2c97, not the vendor kid (not baked)"              |
| empty                                                         | REFUSES: "carries 0 key(s) (none) in a production process"               |
| one key, the named vendor kid                                 | accepts (`refusal_reason` returns None)                                  |

And the gate's own plant, which is the one that proves the wall is reachable in the shipped shape rather
than only the empty case:

    npm run -s check:rehearsal-key -- --plant   ->   self-test: planted second key CAUGHT

`VENDOR_LICENSE_PUBLIC_KEYS` carries the vendor kid and `VENDOR_KID` names it, since 23 Dec 2026: the
keypair was generated offline and the public half baked, and the private half is a passphrase-held PLKEY1
file outside every tree. Before that both were empty, which was the correct pre-launch state - an empty set
fails closed and the packaging gate refuses to ship it. The set may carry more than one vendor kid (a
rotation bakes the next beside the current one); what it may never carry is a key we hold, because a build
that trusted one would verify a licence we signed and no customer's.

One thing this does NOT cover: the artifact. The gate prints "artifact: NOT CHECKED - no build in this tree
(no dist/pharmaos-api, no wheel); the release pipeline runs this with --require-artifact". Source tree and
release ref are checked here; the packaged binary is checked only by the release pipeline.

## An ORDER BY on a column a single transaction cannot distinguish is not an ordering

Two instances, both found by a test that flipped without anyone touching the product.

1. **The receipt's line order.** Every line of one sale is written in one transaction, and the order came from
   `(created_at, id)`. `created_at` is `NOW()`, the transaction's start time, so all lines share it to the
   microsecond and the id - a random UUID - decided. Stable, repeatable, and not the cart. Fixed by writing
   `line_no` on the sale path.

2. **A till's newest activity.** `till_service.last_activity` used `DISTINCT ON (host) ... ORDER BY host,
created_at DESC` over `audit_logs`. Naming a till writes `till.created` and then `till.gateway_applied` in one
   request, so both rows carry the same `created_at`; the query had no second key and Postgres returned whichever
   row the plan produced first. Fixed by adding `chain_seq DESC NULLS LAST` - dense, gap-free, assigned on insert
   by the audit hash chain's trigger, and present in the table the whole time.

The rule: **when the rows you are ordering were written in one transaction, no timestamp that transaction wrote
can order them.** You need a sequence the writer assigns - `line_no`, `chain_seq`, a counter - and if one already
exists, use it. A stable-but-arbitrary tiebreak (`id`) is not a fix either: it makes the output repeat, which is
how a coin flip survives a test suite.

Named, not fixed: `till_gateway_service.last_apply` orders audit rows by `created_at DESC, id`, so between two
rows written in one transaction the random id decides which the screen calls the last apply. Same tiebreak applies.

## A script that proves a component works is not a script that runs the product

`scripts/dev_rehearsal.py` builds the development trust ring, prints its kids and exits. It proves the dev-only
key module works. Its name says rehearsal, a rehearsal sounds like something you run, and it was read as the way
to start the API with the keys we hold. There is no server in it.

The cost: when the vendor trust set became empty by design (the vendor keypair does not exist yet), the wall had
no dev door at all. `vendor_key_ring()` reads `VENDOR_LICENSE_PUBLIC_KEYS` and nothing else, so a process started
any ordinary way trusted nothing and every licence path failed closed - status `license_evaluation_failed`,
activate `E-LIC-007`, and login refused, because the session path needs a valid licence. The rehearsal machine
could not activate a licence, and the tag could not be shot.

`scripts/dev_server.py` is the door: it installs the dev-only keys into the process's map before the app is
imported, then serves. Two locks stay on it - the process must be development (`trust_rehearsal_key` raises in
production), and `PHARMAOS_LICENSE_ALLOW_REHEARSAL_KEY=1` must be said out loud. A door that opens by itself is
not a door, it is a hole.

The rule: **a script that proves a component works is not a script that runs the product.** If the two share a
name, one of them is lying. Before trusting a file because of what it is called, read what it returns.

## A fixture that is never consulted photographs another screen's data under this screen's title

The oversell variance view painted its tab, its filters and its headings, and then nothing. Two capture states
were recorded as blocked on it. The cause was not the component: the harness answers every path beginning
`/api/v1/reports/` from one generic reports handler, and that handler runs BEFORE the fixture lookup. So the
oversell route was answered with a sales report's shape. The view received `data` with no `items` and no
`line_count`, correctly painted an empty screen, and the frame carried the right URL, the right tab and the
right title over the wrong report's answer.

This is the same class as a manifest naming a build its frames were not shot at, and it is worse, because the
manifest can be checked against the frames and this cannot be seen in the picture at all. The frame reads as a
screen with no oversold stock. It is a photograph of the sales report wearing the variance view's heading.

The rule: **a fixture is consulted, or it is a lie.** If a shim answers a route from a generic branch, a
fixture registered for that route is never read, and the state it was written for is photographed as whatever
the generic branch returns. Fix the branch, delete the fixture rather than leaving it as decoration, and say
why in the comment - a fixture nobody consults is worse than no fixture, because it looks like coverage.

The state that finds this is the one that waits on a request that never answers. A loading state that never
leaves loading is the only frame where "the answer never arrived" and "the answer arrived with the wrong shape"
are different pictures, which is why it is worth shooting rather than declaring.

## An assertion counts what the reader can see, and a hidden twin is a finding

The oversell variance screen renders its rows TWICE: a table inside `hidden md:block` and a card list inside
`md:hidden`. Both are in the DOM at every width. So `document.querySelectorAll('[data-ov-row]').length === 3`
passed at 390, where the reader sees no rows at all and the cards are the whole screen. The assertion was
satisfied by a blank panel, which is the same failure the state had been declared blocked on, one layer down.

The same trap has two more shapes, both hit on 2026-12-19:

- **Below the fold.** An element 1017px down an 844px viewport has a non-zero box, so a check that asks only
  whether it exists passes while nothing of it is on screen. A frame of the top of that page shows the filters
  and none of the figures. Where the frame's whole purpose is a particular row, the assertion must require that
  row to intersect the viewport, and the state must scroll it into view.
- **A `display: none` target.** `querySelector('[data-ov-row], [data-ov-card]')` returns the hidden table's row
  first, and `scrollIntoView` on a `display: none` element scrolls nothing - which reads as a scroll that did
  not happen rather than as a target that is not on the page. Pick the first element that actually has a box.

The rule: **an assertion counts visible nodes, and where a screen renders the same content twice for two
widths, the assertion sums the visible ones rather than counting the nodes.** A hidden twin is not a passing
count, it is a finding: it means the frame and the query are describing different pages.

**And a fixture's provenance goes into the frame.** A state may carry a `note`, which the harness writes into
the PNG's own `tEXt` chunks beside the font, the viewport and the tree. A row the product cannot produce - the
negative outstanding in `OVnegative`, refused by `return_service.py` with a 409 - has to say so inside the
picture, because the pack is forwarded and the message that explained it is not.

## A wiring test is proved by removing the wiring

If deleting the thing a test guards leaves it green, the test was testing its fixture. Break the
wiring on purpose, run the test, and read WHICH assertion failed: a timeout or a missing element is
the test failing for a different reason than the one it claims to guard, and that is the failure
nobody checks for. The red has to name the property - `expected 'grant' to be 'role'`, the stale
source - and then the wiring goes back and the test goes green.

This is the general form of the instrument defects this product has actually shipped: a text gate
that always fired, an `under44` column that counted the wrong thing, a scroll probe on the wrong
element, a `body-attr-check` whose root walked nothing. Every one of them would have been caught by
asking "does this fail when I break the thing it is for". Written down on 2026-12-19 by the roles
lane, whose role-change test was verified this way: with the refetch removed it failed on the stale
source, not on a timeout.

## An assertion must be able to fail, and you prove it by breaking the thing it asserts about

A check that has only ever been green is a claim, not an instrument. The way to find out which one you have is
to break the property on purpose, run the check, and watch it go red on that property - then put it back.

Two shipped instrument defects from 2026-12-21, both found this way and neither visible by reading the check:

- **An escape that ate the pattern.** A state asserted `!/\bمفتوحة\b/.test(text)`, inside a template literal,
  where `\b` is a backspace character. The regex could never match the Arabic word it was written for, so the
  assertion held whatever the product did: `!open` was permanently true inside a pack that had already shipped.
  `eslint` could not see it, `check:escapes` could. The assertion was green for the whole life of the state.
- **An assertion measuring a position it never reached.** The post-close state asserted the marker was in view,
  and it was: the marker's own scrollable ancestor was `main` (659 client / 1723 scroll at 1024), and the marker
  sat 275px below the fold of a panel that scrolls. Nothing was clipped and nothing was wrong with the layout -
  the assertion simply measured a coordinate no reader could see. The fix was `scrollIntoView({block:'center'})`
  before measuring, and the tell was that the numbers were stable at every width: a measurement that never moves
  when the thing moves is not measuring the thing.

The rule: **before an assertion counts as evidence, break its subject and watch it fail.** The red has to name
the property, not a timeout and not a missing element. If you cannot make it fail, the check is decoration and
the frame it guards is unverified. This is the same rule as "a wiring test is proved by removing the wiring",
applied to the assertions inside the harness rather than to the product's own tests.

**And the corollary, which cost a night:** when a harness normalizes text, an eaten escape shows up as a
character the reader can see in the diff - a U+00A0 where a space belongs - not as a crash. A pack that reports
text it never normalized is a harness that reported a normalization it did not perform. Read the bytes.
