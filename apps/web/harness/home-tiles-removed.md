# Tiles removed from the home screen, and what brings each back

Decision (main, 18 Dec 7:44 PM): the home screen shows only what goes somewhere. A tile with no
destination is present and broken; an absent tile is honest. All 22 tiles whose `href` was null came
off `apps/web/src/lib/home-tiles.ts`, and the disabled-tile branch in `page.tsx` went with them.

Twelve tiles remain: new_sale, sale_return, sales_view, new_purchase, items, store_items, shortages,
expired_items, expiring_90, financial_position, customers, customer_balances. Every one of them
resolves to a route directory that exists.

A tile comes back the day its destination exists - same day, not next round.

## Removed, with what brings it back

| tile               | section   | comes back when                                                                                                                                                                                       |
| ------------------ | --------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| sale_items         | sales     | a sale-items view exists (a line-level report or a per-invoice items screen)                                                                                                                          |
| returns_view       | sales     | a returns list screen exists                                                                                                                                                                          |
| best_sellers       | sales     | the best-sellers view exists (the reports tab carries the data today, not the screen)                                                                                                                 |
| pending_sales      | sales     | a parked-sales destination exists. It carries the pendingSales counter and was reachable only from inside /pos, so the counter came off with it - a count on a dead tile is a question with no answer |
| out_for_delivery   | sales     | a deliveries screen exists. Carries the outForDelivery counter; there is no such screen, so both came off                                                                                             |
| purchase_return    | purchases | the purchase-return flow lands (being built by another lane, days away)                                                                                                                               |
| purchases_view     | purchases | a purchases list screen exists                                                                                                                                                                        |
| purchase_items     | purchases | a purchase line-items view exists                                                                                                                                                                     |
| purchase_returns   | purchases | the purchase-returns list lands (same lane as purchase_return)                                                                                                                                        |
| supply_requests    | purchases | a supply-requests screen exists                                                                                                                                                                       |
| item_moves         | stores    | a stock-movement ledger screen exists                                                                                                                                                                 |
| extra_revenue      | accounts  | the extra-revenue screen exists                                                                                                                                                                       |
| extra_expenses     | accounts  | the extra-expenses screen exists                                                                                                                                                                      |
| discount_notes     | accounts  | the discount-notes screen exists                                                                                                                                                                      |
| wallets            | accounts  | the wallets screen exists                                                                                                                                                                             |
| wallet_moves       | accounts  | the wallet-movements screen exists                                                                                                                                                                    |
| customer_groups    | customers | customer groups exist as a screen                                                                                                                                                                     |
| customer_discounts | customers | customer-level discounts exist as a screen                                                                                                                                                            |
| suppliers          | customers | a suppliers screen exists (suppliers are reachable inside purchases today)                                                                                                                            |
| stock_ledger       | records   | the stock-ledger screen exists                                                                                                                                                                        |
| supplier_balances  | records   | the supplier-balances screen exists                                                                                                                                                                   |
| transactions       | records   | the transactions screen exists                                                                                                                                                                        |

## Evidence

- before, 390: /downloads/home-before-390.png sha256 39da6eac5efd0ac09296a9602c29643abf0fd098124a3a942ddeee9ff6d1f6fd
- before, 1440: /downloads/home-before-1440.png sha256 04dd07a38792ecefeb2b55045b046a731fea58716b7cad2068195b0e91a44652
- both frames commit 67e3bad, port 3100, pid 36201, build disk=served=DS6Fy_C2z9qRz9GsxuC3z
