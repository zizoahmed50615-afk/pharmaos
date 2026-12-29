# The UI plan, state at the end of 16 December 2026

Written to be picked up cold. Everything here was read or run in this session; where
something was not verified it says so instead of guessing.

## Read this first: two numbering systems

The plan exists twice on disk with different numbers, and the commit history uses the
older one.

- `downloads/uiplan/src/items1-5.ts` is the renumbered list: **item 9 was deleted and the
  rest shifted down**, so its item 9 is the command palette and its item 12 is fullscreen.
- The commits on this branch use the **pre-deletion** numbers: `item 12` in the log is the
  dark theme, `item 21` is the drawer, `item 15` is the undo bar.

Match by name, not by number. The table below uses the source's numbers and names the item
so the two can be reconciled.

## Where the work is

- Repo of record: `zizoahmed50615-afk/pharmaos-platform`, branch `main` at `a2d9d30`.
- Work branch: `feat/ui-plan-no-connection`, **local only, never pushed**. HEAD at the time
  of writing: `1bae65f`.
- Nothing has been merged, nothing pushed, the Windows runner untouched.

## The one environment fact that blocks every server change

The API suite cannot run in this sandbox, and the wall is the interpreter, not pytest and
not Postgres:

- `apps/api/pyproject.toml` requires Python `>=3.12`; this box has only **3.10.12** and no
  3.11/3.12 binary. No root, so no apt.
- The pinned lock does not resolve on 3.10: pip stops at `annotated-doc==0.0.7`, which
  needs `>=3.11`.
- No PostgreSQL **server** binary (clients only, `/usr/lib/postgresql/14/bin`); the repo's
  `postgres:17` compose service cannot run because there is no Docker. A bundled server
  _is_ installable (`pgserver` wheel downloads fine), so Postgres is solvable.
- pytest itself installs fine.

Consequence: every server change waits for CI (a push) or the Windows runner. Do not write
an endpoint that cannot be exercised.

## The nineteen items

State legend: **holds** = built and proved here; **holds (partial)** = the part that needs
no server is done; **blocked** = needs a route or a person.

| #   | Item                                                      | State                    | Evidence                                                                                                                     | What blocks the rest                                                                                                                        |
| --- | --------------------------------------------------------- | ------------------------ | ---------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | UI tests for the web app                                  | holds                    | `npx vitest run` → 399 tests / 59 files, jsdom present                                                                       | —                                                                                                                                           |
| 2   | Extend the manual smoke test                              | **not verified tonight** | `docs/smoke-test-rc3.log` is an older RC3 log                                                                                | Needs someone to check the current manual list; I did not                                                                                   |
| 3   | Tab strip, tab name from its page, one colour per section | holds                    | `67964d8..491b78e`, section tone test, `49ae81d` white-band fix                                                              | —                                                                                                                                           |
| 4   | An unfinished sale survives navigation and a power cut    | holds (partial)          | `099fe73..544c497`, cart store + persistence, `98ec422`                                                                      | Behavioural proof needs the running app and a real DB                                                                                       |
| 5   | Home page with shortcuts                                  | holds                    | `ff3a9af`; captures `home-desktop-*`, `home-narrow-*`, `home-drawer-narrow-*`                                                | —                                                                                                                                           |
| 6   | Navigation opens in a new tab by default, with a setting  | holds                    | `568229e..af5a1bf`; re-checked after the shell rewrite (the mode drives `components/tab-bar.tsx`)                            | —                                                                                                                                           |
| 7   | Top bar with grouped menus                                | holds                    | `180465a..40b19d2`; rebuilt to his mock-up in `ff3a9af` (ten menus, chevrons)                                                | —                                                                                                                                           |
| 8   | Icon column for repeated screens                          | holds                    | `38cf910..57620fa`; redrawn icon-only, twelve slots, in `ff3a9af`                                                            | —                                                                                                                                           |
| 9   | One search, a command palette over existing routes        | holds                    | `5e0c64a..d58d145`, palette capture `4da7fb7`, input-colour fix `c98743b`                                                    | The ingredient source (see 13)                                                                                                              |
| 10  | Complete the sale screen's shortcuts                      | holds                    | every printed key is wired in the page's handler: F2 F3 F4 F6 F7 F8 F9, arrows, +/−, Delete                                  | —                                                                                                                                           |
| 11  | A dark version of the design tokens                       | holds                    | `0de8a70..e581658`; computed counter 862 → **516**, `BASELINE` in `src/lib/theme-migration.test.ts`, `packages/ui` held at 0 | Remaining 516 are in unconverted pages; the ratchet only goes down                                                                          |
| 12  | Fullscreen with large buttons                             | holds (partial)          | `useFullscreen` + chrome hidden (`tab-bar`, `icon-rail`)                                                                     | **The large-button sale layout is not built.** Front-end only, no route needed                                                              |
| 13  | Alternatives by active ingredient with price and stock    | holds (partial)          | Sale-screen entry `8f89fbf`, capture `0d28fa5`; engine is `services/catalog_alternatives.py`                                 | Global search by ingredient needs a new read: ingredient → its products, branch-scoped. `/catalog/ddi-ingredients` returns ingredients only |
| 14  | Undo the last deleted line                                | holds                    | `82695d8`, `PosUndoBar`                                                                                                      | —                                                                                                                                           |
| 15  | A button for the last five invoices                       | blocked                  | —                                                                                                                            | No route lists recent invoices. `returns.py` has `/invoices/lookup` (by number) and `/invoices/{id}/returnable` only                        |
| 16  | Approve the interaction (DDI) dataset                     | blocked                  | `installer/ddi-runtime-release.json` = `NOT_BUNDLED`                                                                         | A pharmacist-signed dataset; not a UI or route question                                                                                     |
| 17  | Home with sections and counters                           | holds                    | `8a0e2a6`, `36bcf82` (four counters served), `ff3a9af` (six blocks)                                                          | —                                                                                                                                           |
| 18  | Closing the shift and the cash                            | blocked                  | `cashier.py` opens a shift with `opening_float` and reports the shift's totals                                               | No close-shift route exists                                                                                                                 |
| 19  | An opening balance locked by approval                     | blocked                  | `cashier.py` accepts `opening_float` with no approval gate                                                                   | No approval route or model                                                                                                                  |

## Blocked on a server route: exactly which one

1. **Ingredient → products** (unblocks 13's global half):
   `GET /api/v1/catalog/ingredients/{ingredient_id}/products?branch_id=&limit=` returning
   the candidate columns `catalog_alternatives.py` already uses (name, strength, form,
   `on_hand`, `selling_price`). The ingredient side already exists:
   `GET /api/v1/catalog/ddi-ingredients?search=`.
2. **Recent invoices** (unblocks 15): `GET /api/v1/invoices/recent?branch_id=&limit=5`.
3. **Close shift** (unblocks 18): `POST /api/v1/cashier/shifts/{shift_id}/close` with the
   counted cash, and the variance it computes.
4. **Opening balance approval** (unblocks 19): an approval gate on the opening float the
   shift-open route already accepts.

All four need the API suite to run, which needs CI or the runner (see the environment fact).

## Blocked on his answer

- **HR module (شئون عاملين)**: the menu is drawn and inert. The spec is parked. Question:
  approve the HR/contracts spec, or keep the menu inert.
- **The brand mark at 32px**: his variants smudge below ~48px. Question: redraw a
  small-size mark, or keep the full mark and never draw it below 48px.
- **Decided already, do not reopen**: the disabled home tiles stay visible with قريبًا
  (his call, relayed 16 Dec). All ten menus stay visible; a menu with no route is inert.
- Outside this plan and still open: the twelve release-queue decisions (employee core is
  blocked on decision 6), the ETA legal path, the runbook key id, and whether a cash refund
  is paid from the till. Those live with the release queue, not here.

## How to prove anything in this document

Render harness (no product build, no network, no runner):

```
cd apps/web
HARNESS_PAGE=<home|settings|card|pos|returns|catalog> \
  [HARNESS_OPEN=palette|drawer|alternatives] [HARNESS_QUERY=<term>] \
  node harness/render.mjs
```

Writes `/downloads/<page>[-open][-query]-{desktop,narrow}-{light,dark}.png` at 1440×1000
and 390×844. `HARNESS_OPEN=alternatives` drives the real counter path: types a name,
takes the out-of-stock result, sets the quantity, opens the alternatives sheet.

Gates that must be green before a commit: `npx tsc --noEmit`, `npx vitest run`,
`node scripts/check-i18n.mjs`. At the time of writing: tsc 0, 399 tests, i18n OK
(2235 keys in both dictionaries).

## What I would do first next session

1. If CI is approved: push the branch, then the ingredient-products route with its tests
   (item 13's other half) - it is the one the pharmacist asked for.
2. If not: item 12's large-button sale layout, which needs no server and is the last
   front-end item with a real user behind it.
3. Item 2 needs a person to look at the manual smoke list; it is the only item whose state
   I could not establish tonight.
