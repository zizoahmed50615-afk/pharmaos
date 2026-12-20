# Inventory: review log

The page is `/inventory`, "المخزون". Its rounds have not started; this file exists
because the page could not be rendered by the capture pipeline at all until now, which
is a prerequisite rather than a finding.

## The harness entry (prerequisite, done)

`harness/entry.tsx` gained an `inventory` page and `harness/fixtures.ts` gained the two
endpoints the page's main state needs:

- `/api/v1/inventory` - six rows in the shape the API returns (`InventoryRow`):
  quantities and prices are strings, `shelf_location` is null on the row that has no
  slot rather than an empty string, and three rows are marked low stock so the
  low-stock treatment appears without any interaction.
- `/api/v1/inventory/drift` - an empty, ok report, which is the normal state and keeps
  the drift banner away.

Fixture rule, since these are claims about the screen: values are what the store
returns, not what a column would like. If a capture shows something strange, the first
question is whether the fixture put it there.

## First captures, both themes at both widths

One render, four captures, six rows:

viewport theme table width horizontal overflow clipped elements
1440 light 1102px 0 0
390 light 435px 0 0
1440 dark 1102px 0 0
390 dark 435px 0 0

The 390 capture needs its own note for the inventory round rather than a fix here: the
table is 435px wide inside a 390px viewport and the page does not overflow, so the table
is scrolling horizontally inside its card. That is a real narrow-screen behaviour for a
ten-column stock table and should be judged as such, not mistaken for a clean result
because the document did not overflow.

## What these fixtures cannot produce, and why it matters

Named rather than discovered later, because a review that believes it has seen the page
has seen six rows:

- **Error states.** Every endpoint returns 200. A failed inventory query, a permission
  refusal and a licence problem all render their own treatments and none of them is
  reachable here.
- **Empty inventory.** The empty table, and the difference between "no stock" and "no
  results for this filter", are not shown.
- **Drift.** The report is `ok: true` with no rows, so the drift banner and its row
  list have never been seen.
- **Filters and sort.** `low_stock`, `shelf`, `zone` and `sort=location` are query
  parameters the fixtures ignore: the page sends them, the mock answers the same six
  rows whatever they say. Any filter behaviour is therefore unmeasured.
- **Pagination.** Six rows against a limit of 100; the pager never appears.
- **The three dialogs.** Receive-batch, stock settings and the batches list each call
  their own endpoints (`/api/v1/inventory/batches`, medication search, suppliers) and
  none of those is fixtured, so opening them in this harness shows an error inside the
  dialog rather than its content.
- **Roles.** The fixtures sign in one pharmacist. Anything gated on `canSeeFinancial`
  or on a role other than pharmacist is not exercised.
- **The expiry windows.** `?window=expired` and `?window=expiring` select tabs whose
  queries are the same fixtured endpoint, so the tabs switch but their content does not
  change.
