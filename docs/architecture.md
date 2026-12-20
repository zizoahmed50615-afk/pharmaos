# Architecture and system design

PharmaOS is a pharmacy operations system: a FastAPI service, a Next.js web app, and
a component package shared by every screen. This document describes the shape of
the system and, more importantly, the decisions that shape it, each with the
reason it was made. A decision recorded here is not a description of what the code
happens to do; it is a rule the code is held to, and a change that breaks it needs
a reason written beside it.

## Correction: Arabic trigrams follow the CTYPE, not the locale provider

An earlier version of this section said that the builtin C.UTF-8 provider gives
no Arabic trigrams and that ICU ar-EG restores them, so losing ICU would cost a
pharmacist near-miss Arabic search. That was wrong, and the repository already
said so in `apps/api/scripts/reset-test-db.sh` - a comment I wrote a confident
note without reading. The measurements:

- `show_trgm('بانادول')` returns 0 on a cluster whose ctype is `C`, under the
  builtin provider AND under ICU ar-EG. ICU does not buy Arabic trigrams.
- It returns 8 when the ctype is a UTF-8-aware libc locale (`C.UTF-8`), which is
  what this tree's scratch database uses (`LOCALE 'C.UTF-8'`): measured on the
  merged tree, ICU ar-EG provider with ctype `C.UTF-8`, 8 trigrams.
- Windows has no `C.UTF-8` libc locale, so a Windows cluster cannot have that
  ctype at all.
- The product's search does not depend on any of it. It matches on
  `pharmaos_search_key()`, an ASCII key: measured on the same database, 14
  trigrams, and 0.800 similarity between بانادول and بنادول under every provider
  and ctype.

So Arabic search is not the stake. The ICU decision stands for the reason the
tree gives: a deterministic Arabic collation from the shipped ICU library rather
than from the operating system, so `ORDER BY` on Arabic text behaves the same on
every machine. The risk of losing ICU is **collation determinism on Windows**,
not search. Stated in those words so the next reader does not inherit the wrong
rationale and re-litigate the wrong thing.

## The largest unverified assumption in the tree: ICU ar-EG on the bundled Windows PostgreSQL

The assumption: `--locale-provider=icu --icu-locale=ar-EG` works on the bundled
Windows PostgreSQL binaries. It is demonstrated on Linux only. On Linux, on this
tree's own cluster: provider `i`, locale `ar-EG`, collate and ctype `C.UTF-8`,
`show_trgm` returning 8 for an Arabic word, and the search key returning 14
trigrams at 0.800 similarity - those are the numbers a Windows run should be
compared against, and they are the measured half of this section.

It has NOT been run against the Windows build that ships in the installer, and
that build needs the runner. The difference between the two is the whole risk.

If it fails there, four files carry the assumption and flip together:

- `apps/api/src/pharmaos_api/services/backup_service.py` (`_init_staging`, the
  staging cluster a restore drill builds, lines 1262-1263)
- `installer/smoke-test.ps1` (the device chain the installer gate runs)
- `tools/test-local.ps1` (the local harness that mirrors the installer contract)
- `tools/check-migrations.ps1` (the migration harness that mirrors it too)

The proof owed is one runner job: `initdb --locale-provider=icu --icu-locale=ar-EG`
on the bundled binaries, then `show_trgm` on an Arabic word, then the catalogue
search tests.

## A rule this cost us: the repository can be more correct than the agent reading it

A comment in the tree had already recorded, with numbers, that ICU does not give
Arabic trigrams. I wrote a confident architecture note contradicting it, because
I reasoned from the provider name instead of grepping for the claim. Before a
claim goes into a document other people will act on, grep the tree for it: if the
tree disagrees, the tree is the evidence and the note is the guess.

---

## Motion rule: transient cues never move anything, state changes may

A cue that appears while the cashier is working - a line whose stock is being
checked becoming a line whose stock is not confirmed - must not move a single
pixel. The finger that just pressed plus is still on the button, and a row that
slides under it turns a correct press into a wrong one. The stock cue therefore
gets a reserved line in the row at narrow width (195px per cart row at 390 instead
of 163) and a pack assertion, S14, that fails if anything moves when it appears.

A change of state may reflow the page. A sale becoming blocked is not a cue: the
screen has changed what it is for, and the blocking sentence belongs where a
cashier reads it. It is not reserved, and the numbers are the reason: reserving
the notice's 42px would cost that space on every cart at every moment to avoid a
shift that happens once, and it would not save the finger anyway, because the
pressed row grows 22px of its own when its warning appears, so the plus button
moves 64px either way.

The test for a new element is which of the two it is, not how big it is. If it
appears and disappears while a person is mid-gesture, reserve its space. If it
means the screen has changed state, let the page reflow and measure the cost.

---

## 1. Layers

```
apps/api/src/pharmaos_api/
  routers/     HTTP surface, one module per resource (pos, catalog, inventory, ...)
  services/    business rules: sales, stock, pricing, DDI, prescriptions, licensing
  models/      SQLAlchemy models; migrations under migrations/
  security/    authentication, permissions, branch access
  printing/    receipt and label rendering, printer context
apps/web/src/
  app/         Next.js App Router; route groups per workspace
  components/  screen-level components
  lib/         API client, stores, formatting, i18n, navigation
packages/ui/src/
  primitives   button, card, input, field, badge, modal, drawer, data-table,
               popover, icon, and the bidi/LTR helpers
harness/       the render pipeline that produces packs and captures
```

The boundary that matters most: **rules live in `services/`, not in the routers and
not in the browser.** A router validates its inputs and calls a service; a service
owns the transaction and the invariants. The web app can warn early, but it is not
the authority for anything that costs money or moves stock.

## 2. State management in the web app

- **Server state** is React Query. Every fetch has a query key that includes the
  branch or entity it belongs to, so a change of branch or user cannot silently
  reuse another scope's cache.
- **Client state that survives a screen** is a small Zustand store: `pos-cart-store`
  (the cart, per tab, with an undo record), `tabs-store`, `auth-store`,
  `theme-store`, `locale-store`, `toast-store`. Stores hold what the server does not
  own, and they are serialisable so a cart can be parked and restored.
- **Derived state is computed, never stored.** The stock issues in the POS are a
  pure function of the cart, the branch and the stock map (`pos/stock-issues.ts`),
  not a field kept in sync by hand. That is why the guard can be tested in
  isolation, and why a bug in it fails a unit test rather than a screen.

## 3. Routing

Next.js App Router with a route group per workspace: `(app)/pos`, `(app)/catalog`,
`(app)/inventory`, `(app)/reports`, `(app)/settings`, plus `login` outside the group.
The group layout owns the shell (header, navigation, workspace tabs) and the single
scroll container; screens own their content and must not introduce a second
vertical scroller without a reason recorded in the code.

## 4. Theming, RTL and tokens

- Theme is an attribute on `<html>` (`data-theme="dark"`), so a theme switch is a
  paint change, not a re-render, and every component reads the same variables.
- The palette, radii and type scale are CSS custom properties in
  `apps/web/src/app/globals.css`: `--panel`, `--radius-sm|md|lg`, the text and
  border colours. Tailwind maps them (`--color-panel: var(--panel)`), so
  `bg-panel` and `rounded-md` are token reads, not literals. `rounded-md` is 10px
  because `--radius-md` is 10px; a component that writes `rounded-[10px]` has
  bypassed the token.
- Direction: the document is `dir="rtl"` for Arabic and `dir="ltr"` for English.
  Layout uses logical properties (`ms-*`, `me-*`, `text-start`), so one stylesheet
  serves both directions. Anything that must not mirror (phone numbers, barcodes,
  amounts in a numeric column) is wrapped in the LTR helper from `packages/ui`.
- Numbers and dates go through `lib/format.ts`; no component formats money itself.

## 5. The gates

`npm run check:all` is the whole contract, run as eleven separate scripts because
the single command exceeds the CI call window:

| gate             | what it refuses                                                                                                              |
| ---------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| `typecheck`      | any type error                                                                                                               |
| `check:i18n`     | a key in one dictionary and not the other, a token mismatch, an unresolved template key, an Arabic string using a Latin dash |
| `check:design`   | arbitrary values and raw colours above their ceilings, physical direction properties, unisolated LTR text                    |
| `check:tokens`   | a class token in the source that the compiled stylesheet does not contain                                                    |
| `check:tables`   | a table whose header and body cell counts disagree                                                                           |
| `check:fields`   | a form field whose label is not associated with it                                                                           |
| `check:labels`   | a tile label that needs an ellipsis at 390px                                                                                 |
| `check:leading`  | Arabic line-height below the floor                                                                                           |
| `check:contrast` | a declared pair below AA in either theme                                                                                     |
| `lint`           | errors (warnings are tracked, not blocking)                                                                                  |
| `test`           | any failing test                                                                                                             |

Two of these earned their keep in one day. `check:tokens` caught a bare `end`
class token that a component emitted into a `className` template, which no type
system would have seen. `check:design`'s arbitrary-value ceiling caught a new
`rounded-[var(--radius-md)]` and forced the theme scale instead.

## 6. Test strategy

Three layers, each with a different failure it is meant to catch:

1. **Unit tests** for pure functions: stock issues, pricing, formatting, cart
   persistence, DDI claims. Fast, and they fail with a name that says what broke.
   The stock guard's eight tests live here.
2. **Component tests** (Vitest + Testing Library) for a component's contract:
   which role it renders, which label it carries, what it does when disabled.
3. **Render evidence**: the harness renders the real page at 1440x1000 and
   390x844 in both themes, asserts the state in the page before the shutter,
   writes a measurement pack beside each capture, and refuses to write anything
   when the state assertion does not hold. This is not a test suite; it is the
   artefact a reviewer reads.

A test is only trusted after it has been seen failing for the reason it exists.
The stock guard's tests were proved by replacing the comparison with `false`: four
went red, three stayed green, and the pattern showed each assertion tests its own
thing.

## 7. Decisions, with reasons

**The accessibility tree is the test, not the DOM.** A node with `display:none` is
absent from the tree but present in the DOM. When a narrow-width total is hidden at
wide widths, the question that matters is how many totals a screen reader
announces, so the check counts nodes in the accessibility tree (`Accessibility.
getFullAXTree`) rather than elements in the document. The narrow total therefore
stays in the DOM with `display:none` at 1440: a JS width test cannot run on the
server, and a hydration flash with no total at 390 is worse than an inert node.

**Stock fails open on an absent entry, and absent is made visible.** When a
medication has no entry in the stock map the sale is not blocked: an absent entry
can mean a medicine with no stock record at all, and blocking would stop a
pharmacist selling stock on their own shelf. But absent must not look like
checked-and-clear, so a line whose stock was never verified carries a dashed cue
and a sentence that says it was not checked. The sentence is separate from the
blocking sentence and never says the sale cannot complete.

**The stepper is not capped; the sale is refused.** A prescription may need more
than the shelf holds, and a stepper that silently stopped at the available count
would hide the shortfall. So the increment lands and the guard refuses, naming the
line and how short it is, in a unit that can be dispensed.

**Stock has three states: CHECKING, UNKNOWN, KNOWN.** "Not yet" is not "never". A
line whose answer is still in flight must not wear the unknown cue, because a
dashed border on every row for the length of a slow request teaches a cashier to
ignore the cue on the day it means something. So there is one cart-level line
saying a check is running, per-line cues only after an answer has resolved and the
medicine was absent from it, and nothing when the line is known.

**The running total appears twice at narrow width, on purpose.** Below `sm` the
totals bar is in flow under the cart card, because a bar floating at 390 cannot
clear a row's controls. That puts the amount a cashier reads after every item below
the fold, so the cart card's header carries the same computed value at narrow width
only. One variable feeds both, and the pack refuses to be written unless the two
strings are equal, including the currency.

**The server is the last line of defence for stock.** The sale endpoint selects
active, non-expired batches ordered by expiry (`with_for_update()`), sums them, and
refuses with `E-STK-001` when the quantity exceeds them, inside the sale
transaction, so two terminals cannot both take the last box.
`tests/test_skeleton_sale.py::test_insufficient_stock_persists_nothing` asserts the
refusal and that no invoice, stock movement or batch change persists;
`tests/test_audit.py` asserts no `invoice.created` audit row is written on refusal.
The browser's stock map is an early warning. This property is what makes the
blocked-sale family honest, and it is the first thing to check if a future change
moves stock checks into the client.

**One live region per meaning.** Duplicate live copies of one sentence are a
defect: the same sentence announced twice is worse than a sentence announced late.
Where two surfaces must both show a sentence, one speaks and the other is text. The
pack records each region's role, its text before and after, and whether it was in
the viewport when it mutated, because a region that speaks from off screen is its
own finding.

**A probe must fail when it measures nothing.** Every instrument fault this round
came from a probe addressing something other than the live page: a button
reference held across a re-render, a first match that was not the intended node, a
regex that cut a sentence before its last word. The rule now is: re-resolve the
target immediately before acting, assert it is connected, assert the effect
landed, and read a whole element's text rather than a slice of it.

## 8. What is deliberately not here

- No client-side stock ledger. The cart holds what the cashier intends to sell; the
  server holds what exists.
- No global mutable singletons beyond the small stores listed above.
- No second scroll container inside a screen without a written reason; the cart
  card's capped list at narrow width is one, and its reason is in the code.
