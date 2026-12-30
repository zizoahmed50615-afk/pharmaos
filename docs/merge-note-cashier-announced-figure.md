# Merge note — `cashier-announced-figure`

Branch: `cashier-announced-figure`, branched from `origin/integration` at `1d61509`.
Assembled by: the plan execution writer. Nothing here touches `plan-execution`.

## What lands

Part 3's exit condition — *a cancellation after the close does not change yesterday's announced total
except by a settlement document that names the change* — held in the API and did not hold on the
screen. The cashier day report showed one figure, `total_sales`, labelled «إجمالي المبيعات». That figure
is the day's **completed** sales and it drops when an invoice is cancelled after the drawer closed, so
the screen a cashier opens the next morning showed a number that no longer matched what they announced,
under a label that claimed to be the day's sales. `DayZReport` in the web client did not declare
`total_sales_as_announced` or `settlements` at all, so the two fields that explain the change were
invisible to the whole client.

Four files carry the change:

- `apps/web/src/lib/api.ts` — `DayZReport` declares `total_sales_as_announced: string` and
  `settlements: { count: number; total: string }`.
- `apps/web/src/lib/i18n.ts` — new keys `cashier.total_sales_completed_now`,
  `cashier.total_sales_as_announced`, `cashier.settlements_after_close`, `cashier.settlements_none`,
  `cashier.settlements_count`. **`cashier.total_sales` is deleted, not renamed**: once the tile stopped
  using it, `check-i18n` failed it as an orphan, and the dead-keys list is a floor rather than a place
  to file a key a change orphaned. Nothing else in the tree reached it.
- `apps/web/src/app/(app)/cashier/page.tsx` — the Z report's first cell now holds completed-now, the
  announced figure beside it (highlighted), settlements as its own line, then net sales without a
  highlight. Settlements with no documents says «لا تسويات بعد الإغلاق» in the figure slot instead of
  vanishing: a missing line and a zero are different facts.
- `apps/web/harness/entry.tsx`, `apps/web/harness/states/cashier.mjs` — `?query=announced` is the same
  branch day with one cash invoice cancelled after its close (completed and the cash bucket fall by
  30.00, the invoice count falls by one, the announced figure does not move, a settlement of -30.00
  names the change), and two states assert it.

## The three states

| state | asserts | fails without the change |
| --- | --- | --- |
| `CASHannounced` | two tiles, different figures, announced the larger, settlements present at -30.00 with its count, and the pair in one order | yes — with `total_sales_as_announced` made to follow the completed figure it went red: completed 5170, announced 5170 |
| `CASHday` | on a resting day the two figures agree and the settlements tile is **present** saying there are none | yes — with the settlements tile rendering an empty string it went red with the label alone |
| order guard (in both) | completed to the right of announced when they share a row (RTL), completed above it if a layout ever stacks them, measured at every captured width | a reflow at 1440 / 1440-coarse / 1024 / 768 / 390 fails the run |

## Checks run on this tree

`npx tsc --noEmit` clean; `check-i18n` OK (4401 of 4401 accounted for); `check-rawkeys` OK;
`check-state-copy-literals` PASS with no new pin. Frames at 1440 and 390 for the cancelled and the
resting day, read visually: RTL holds, the two labels are unambiguous at both widths, and the pair's
order is the same at both.

## The trap worth carrying

`total_sales` is the day's **completed** sales and it **drops** on a cancellation after the close.
`total_sales_as_announced` is the figure that must not move. Anyone asserting on `total_sales` will
"find" a defect that is not there.
