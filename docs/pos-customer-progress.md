# POS customer surface — progress on `feat/pos-customer`

Branched from `feat/enterprise-transformation` at `a6c372a2`. This branch is the only writer
here; it is not merged into the code branch and does not push to it.

## The finding that shaped the lane

The screen was not missing a customer surface. At `a6c372a2` it had a customer card with a
search field at `lg` and up (`CustomerPicker`, `apps/web/src/app/(app)/pos/page.tsx:6518`), a
Modal sheet with a second copy of the same picker below `lg` (page.tsx:5419), a picked-customer
pill, loyalty redemption, and a credit tender the payment dialog offered whenever a customer was
attached.

What was broken is narrower and worse: the card was `hidden lg:block`, so below 1024px its
search input was still the first match in the document, and the harness driver that produces the
gate's `pos/customer` row typed into that invisible input (`apps/web/harness/entry.tsx`, the
`open=customer` branch). At 390 the customer state was never produced, so the row measured the
cart state twice — the "renders identical text to a sibling state" failure the contrast gate
records for `pos/customer`.

## Units, each with what proves it

1. **One surface instead of two** — `apps/web/src/components/pos-customer-panel.tsx`: one line
   (name, phone, loyalty points, what they owe, switch/clear) and one `Drawer` on the ui
   primitive, `side="end"` (logical, so it opens from the inline edge in both directions), closed
   at sale start, opened by F1 or the one button. The old card and the Modal copy are gone.
   *Proven by:* the page has no second picker (the `CustomerPicker` function and the
   `quickOpen === 'customer'` sheet are deleted), and the harness driver now opens the surface
   instead of typing into a hidden input.

2. **The rules, as a module with no imports** — `apps/web/src/app/(app)/pos/customer-rules.ts`.
   *Proven by:* `apps/web/scripts/prove-pos-customer-rules.mjs` (17 checks, run with
   `node --experimental-strip-types`, no node_modules needed) and its vitest twin
   `customer-rules.test.ts`. Each rule was run with its defect planted and went red on exactly
   its own check, then green again on restore:

   | plant | red check |
   | --- | --- |
   | `onAccountAllowed` drops the credit-terms condition | `grant but no terms: no control` |
   | every row ranks equal in `orderMatches` | `phone match comes first` |
   | `newCustomerReady` accepts any phone string | `one digit: not ready` |
   | `anonymousSaleSteps` ignores an open drawer | `an open drawer is a step` |
   | `looksLikePhone` drops the letters guard | `a name with a digit is not a phone` |

3. **A customer can never be created from a partial number** — typing only searches; the one
   write path is a form whose save button is disabled until a name and a mobile number are
   present, and a 409 duplicate is shown as candidates and needs a second, deliberate press.
   *Proven by:* `pos-customer-panel.test.tsx` (mounted, API mocked) — no write while typing, the
   save button's disabled state, and the exact body sent.

4. **On account is a gate** — the control exists only when the customer has credit terms and the
   cashier holds `sales.credit`; the payment sheet then opens as one credit line for the rest.
   *Proven by:* the three cases in `pos-customer-panel.test.tsx` and the four in the rules proof.

5. **The API answers only what the till may know** — `GET /api/v1/pos/customers?search=` and
   `GET /api/v1/pos/customers/{id}` return id, name, phone, loyalty_points, balance,
   credit_limit and nothing else; the search is the customers list's own two arms, extracted to
   `customer_search_arms()` so the two screens cannot disagree.
   *Not yet run:* the Python suite needs PostgreSQL, which this sandbox does not have. Compile
   check only (`python3 -m py_compile`), and the release queue's gate is the first real run.

6. **The server refuses the tender too** — `sales.credit` is checked in the sale route before
   any work, so the UI gate is not the only gate. New permission in
   `packages/shared/src/permissions.ts`, seed regenerated (67 permissions, 175 grants); the
   default matrix grants it to every role that can sell today, so nothing is removed and a
   pharmacy can withhold it.

7. **Focus and keys** — Esc closes the drawer (the primitive's own handler) and the page then
   focuses the barcode field (`[data-pos-scan]`); the drawer joins `modalOwnsScreen`, so F4/F8/
   Delete cannot act on the sale behind it.

## The commands that prove this branch

Run from the repository root, in an environment with `node_modules` installed
(`pnpm install --frozen-lockfile`). In order, and each one is the thing it says it is:

1. **Types**
   ```
   pnpm --filter @pharmaos/web run typecheck
   ```
   The new files are `apps/web/src/components/pos-customer-panel.tsx`,
   `apps/web/src/app/(app)/pos/customer-rules.ts` and the two test files beside them; the page
   wiring is in `apps/web/src/app/(app)/pos/page.tsx`.

2. **The rules and the mounted panel**
   ```
   pnpm --filter @pharmaos/web exec vitest run \
     src/app/'(app)'/pos/customer-rules.test.ts \
     src/components/pos-customer-panel.test.tsx
   ```
   The rules file also runs with no `node_modules` at all, which is how it was proved here:
   ```
   node --experimental-strip-types apps/web/scripts/prove-pos-customer-rules.mjs
   ```

3. **The row this lane exists for** — needs a built bundle and Chrome, so it runs where the
   harness runs:
   ```
   pnpm --filter @pharmaos/web run build
   pnpm --filter @pharmaos/web run check:contrast-rendered -- --pages pos --widths 1440,390
   pnpm --filter @pharmaos/web run check:target-size
   ```
   The row is `pos/customer` in both. It should measure the customer state now rather than the
   cart: the harness driver (`open=customer`) opens the drawer and types into
   `[data-pos-customer-search]`, and the state attaches the fixture customer, whose name S6
   already asserts is on the page.

4. **The API side** — needs PostgreSQL (`TEST_DATABASE_URL`), which this sandbox does not have:
   ```
   pnpm --filter @pharmaos/api exec pytest tests/test_receivables_w2.py tests/test_customers.py -q
   ```
   Those two are the ones the change can break: the credit tender now needs `sales.credit`
   (granted to every selling role, so the default fixtures keep passing), and the customers list
   now builds its search arms through `customer_search_arms()`.

## Still open

- `pnpm install` in this sandbox adds ~16 packages per two minutes (≈460 for the web filter), so
  `typecheck`, `vitest` and the design gates have **not** run here. CI on the branch is the
  first execution of the JS tests.
- The contrast/target-size rows for `pos/customer` need a bundle build and Chrome; not run here.
- `pos-customer-panel.test.tsx` has not been executed anywhere yet.
