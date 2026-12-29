# STATUS — POS lane, 18 Dec 00:35

Branch `lane/gates-empty-state-design` at `76492f8`, cut from `origin/ui-pos-rounds` @ `06b620f`.
Companion branch `fix/strip-dead-band-and-cut` at `a66c37a` (the strip work alone; it is also contained in
the lane branch). `STATUS.md` itself lives on branch `status/lane`.

Every commit listed below printed its own gate line on its own tree before it was made. The line is
"11 gates run, 11 pass, 0 fail" and "676 of 676 tests" throughout.

---

## 1. What is done at 76492f8

- **The contrast gate reads the screens, not only the primitives** (`433cd16`): it harvests from
  `apps/web` as well as `packages/ui` — 91 files scanned, 96 pairs emitted, 33 distinct, 18 distinct on
  theme tokens = 36 measurements across both themes, 0 below 4.5:1. It read 21 files and 13 declared
  pairs before. It found and I fixed three real failures in product code (pos chip 3.15:1 light, the same
  chip 1.35:1 dark, a palette pair). Proved to bite by plant: `bg-danger text-ink` went red at 3.70:1
  light and 2.23:1 dark. A scan that harvests nothing fails as a broken scan.
- **The label gate judges every icon+label pair app-wide** (`6a10cdb`): 144 pairs across the 11 pages the
  harness renders at 390, 820 and 1100, up from 105 on the home page alone. Proved by plant: a 24px
  max-width on the label went red with 34 clipped and 34 ellipsised at 390.
- **EmptyState exists and the screens use it** (`6de7b7e` primitive, `3ebcb63` pos, `f49c687` reports,
  `c1c8588` cashier, `6d22f99` QueryState, `185114a` pos fills its body): a primitive in `packages/ui`
  with 3 tests, plus 4 commits converting 14 sites — pos 1, reports 12, cashier 1, and QueryState's empty
  branch, which is reached by eight more screens (tills, notifications, alerts, customers, catalog,
  receivables, finance, compliance).
- **The design route shows both themes side by side** (`65935df`): two panels, each carrying its own
  `data-theme`, at 390 and 1440. Frames: `/downloads/design-both-themes-390.png` (390x4723) and
  `design-both-themes-1440.png` (1440x2349), both panels 4463px and 2089px tall. Light needed
  `[data-theme='light']` in `globals.css` because its tokens lived only on `:root`.
- **The raw-value ratchet** (`dcef482` … `76492f8`): raw values 149 in 39 files → 18 in 9 files. Fixed
  palette utilities 73 → **0**. Unthemed contrast pairs 20 → 2. Six commits, each moving the budget,
  `UNTHEMED_BASELINE` and the theme-migration baseline in the same commit as the conversion.
- **The receipt's numbers exist once** (`0a891fc`): `.receipt-print` carries `--receipt-ink`,
  `--receipt-paper`, `--receipt-body-size`, `--receipt-line-height`, `--receipt-margin`,
  `--receipt-rule-gap`, `--receipt-rule-width`, `--receipt-width-80/58/sheet`; `.receipt-sheet` applies
  them. pos and returns name no colour, size or width. 16 raw values out of component code.
- **The logo's colours exist once** (`924de0f`): `--brand-blue`, `--brand-green`,
  `--brand-mark-height`, `--brand-mark-width`, identical in all three token blocks because the mark must
  not follow the theme.
- **Repeated sizes became decisions** (`76492f8`): `--sheet-max-h` 85vh (nine modal panels),
  `--sheet-max-h-tall` 90vh (the confirm dialog), `--tracking-code` 0.3em (TOTP and device codes).

Two tests were rewritten to stricter contracts rather than relaxed, both named in their commits:
`tab-strip.overflow` (three assertions that said `truncate` — the utility that WAS the ellipsis he asked
to remove) and `expiry-warning-banner` (which asserted a severity by the amber it did not contain).

## 2. What is open

- **18 raw values in 9 files, all single-use sizes.** pos's panel heights in `dvh` and its two shadows,
  the exchange panel's and parked sales' min widths, the toaster's and top-menus' caps. Open because each
  is one use: naming them is a per-surface design decision, not the de-duplication that closed the rest.
  **Not blocked on anything outside this lane.**
- **Empty-state frames for three of the four screens do not exist.** pos is photographed
  (`/downloads/empty-pos-1440.png`, cart glyph centred in its body). reports, cashier and tills render
  fixture data in the harness, so their empty branches are never in the DOM. I tried a global `?empty=1`
  in the harness fetch shim and reverted it: emptying every list also empties the branch list, and the
  shell then shows "لا يوجد فرع. أنشئ فرعًا أولًا" instead of the screen under test. **Blocked on
  per-page empty fixtures in the harness** — a harness change, not a product change.
- **Two unthemed contrast pairs remain**, both `white on primary-600` (the locale toggle's selected
  state): white is not one of our tokens, so the gate cannot resolve it to a hex value and lists it
  instead of measuring it. Not blocked; it needs `--on-primary` to be the only white in that spot.
- **Nothing on this branch is folded.** Folding is the owner's action. Note that the lane branch
  **contains** the strip commits, so fold either `fix/strip-dead-band-and-cut` (strip only) or
  `lane/gates-empty-state-design` (strip + gates + empty state + ratchet) — not both.

## 3. The seven council changes

1. **TOKENS — partial.** No component declares a raw colour: `raw-colour` is 0 in 0 files. 18 raw values
   remain, all sizes. The token layer itself (`packages/ui`, `globals.css`) was not restructured by this
   lane.
2. **THEMING — complete for what a gate can prove.** Light and dark resolve only through tokens; the
   contrast gate measures both themes over both packages and exits non-zero (36 measurements, 0 below
   4.5:1); a planted violation fails it.
3. **RTL — not started in this lane.** The existing gates are green on this branch (`physical-direction`
   0 in 0 files, the per-line bidi gate, the icon-side check), but I changed nothing about RTL myself.
4. **SPACING AND BORDERS — partial.** Borders come from tokens everywhere I converted; the repeated
   spacing decisions are named (`--sheet-max-h`, `--sheet-max-h-tall`, `--tracking-code`,
   `--receipt-*`). The 18 single-use sizes above are the remainder.
5. **ARCHITECTURE — not started.** Other lanes own it; I did not touch boundaries, data access or i18n
   modules.
6. **PRIMITIVES — partial, one of seven.** EmptyState is built, exported, tested and used by 14 sites
   across 12 screens. IconSlot, Field, PageHeader, DataTable, Drawer and Popover already existed before
   this lane; I verified their gates are green and changed none of them.
7. **THE /design ROUTE — complete.** Both themes side by side at 390 and 1440, captured as full-page
   frames from the top, with the token values read from each panel rather than from the document.

## 4. Ready to fold today?

**Yes, with two conditions.** The branch is green on its own tree (11/11 gates, 676/676 tests at
`76492f8`) and contains nothing half-finished.

The two conditions for whoever folds it:

1. Fold one branch, not both: `lane/gates-empty-state-design` already contains
   `fix/strip-dead-band-and-cut`'s two commits (`3b1bcf4`, `a66c37a`).
2. Expect the gate to print `18 raw values in 9 files` and `2 palette pairs` on the merged tree. Those
   are the recorded remainders, not new debt: the budget file is exact in both directions, so if the
   merge changes the count the gate will say so and the number must be corrected to what the tree
   measures — never raised above it.

Not blocking the fold, but the next agent should pick up first: the empty-data harness fixtures, so the
three missing frames can be photographed, then the 18 single-use sizes surface by surface.
