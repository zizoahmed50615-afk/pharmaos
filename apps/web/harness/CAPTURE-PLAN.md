# Capture plan: the states that need a frame

Written while the rehearsal device was locked by the licence tamper flag, so that the shoot is
mechanical the hour it clears. Every row names the state, the route, the widths and themes, and
what the frame has to prove. A frame that does not prove its row is not a capture.

Rules that apply to every row: pin a commit, never a branch; the shoot script kills any listener
on 3100 first; every frame carries commit, port and serverPid in its JSON line; read the pixels
before reporting, and describe what the frame shows rather than what the code says it shows.

## A. The empty states (the type step landed in packages/ui/src/empty-state.tsx: title 16, body 14)

For each: does the sentence fit without clipping, does the action button sit under it, and does the
creatable wording ("من الزر الموجود أعلى الصفحة") wrap cleanly at 390.

| state                             | route                       | how to reach it                          | proves                                           |
| --------------------------------- | --------------------------- | ---------------------------------------- | ------------------------------------------------ |
| FILTERED, catalogue               | /catalog                    | type `zzzz` in the search, requestSubmit | one sentence, no footer, x in the field          |
| CREATABLE, customers              | /customers                  | empty list on this device                | longer wording wraps at 390                      |
| CREATABLE, tills                  | /tills                      | empty list on this device                | longer wording wraps at 390                      |
| GOOD NEWS, receivables            | /receivables                | nothing outstanding                      | the sentence reads as good news, not as an error |
| FILTERED, finance expenses        | /finance                    | a category with no rows                  | filtered branch, not the creatable one           |
| CREATABLE, finance expenses       | /finance                    | no filters, no expenses                  | creatable branch                                 |
| GOOD NEWS, trust review           | /settings/trust (review)    | empty queue                              | the good-news sentence                           |
| GENUINELY NOTHING, trust coverage | /settings/trust             | no coverage data                         | the honest-nothing sentence                      |
| shortages                         | /shortages                  | no matching rows                         | sentence fits at 390                             |
| purchases / po                    | /purchases                  | no orders                                | hint sentence under the state                    |
| inventory                         | /inventory                  | branch with no stock                     | sentence + no action                             |
| prescriptions, controlled         | /prescriptions, /controlled | no rows                                  | sentence fits                                    |
| compliance (3 states)             | /compliance                 | each of the three tabs                   | three distinct sentences, not one repeated       |
| alerts, notifications             | /alerts, /notifications     | empty                                    | sentence fits                                    |
| parked sales                      | /pos                        | no parked sales                          | sentence fits                                    |
| reports range                     | /reports                    | a range with no data                     | hint sentence under it                           |

## B. POS edge states whose copy moved to Egyptian at fe14edf (not yet framed)

| state                           | how                                       | proves                                              |
| ------------------------------- | ----------------------------------------- | --------------------------------------------------- |
| stock unknown                   | a line whose stock could not be read      | "الرصيد مش متحقق منه" renders, does not clip at 390 |
| alternatives panel, empty       | a drug with no alternatives               | "مفيش صنف مسجّل بنفس المادة الفعالة"                |
| alternatives, no basis          | a drug with no active ingredient recorded | the second sentence                                 |
| DDI check, no approved relation | a pair with no approved relation          | "مفيش علاقة معتمدة في الإصدار"                      |
| DDI check, identity missing     | a cart line with no ingredient link       | "الفحص ماحصلش"                                      |
| expired / quarantined batch     | scan a batch past expiry                  | "فمش ممكن تستلمها ولا تبيعها"                       |
| exchange refusal                | an invoice that cannot be exchanged       | "مش ممكن استبدال الفاتورة دي"                       |
| printer missing                 | no thermal printer configured             | "مفيش طابعة حرارية مهيأة"                           |

## C. Already captured and READ (evidence)

- customers at 390, fb6135bc: the creatable wording wraps onto two centred lines, nothing clipped,
  "إضافة عميل" in the header above it. This was the sentence at risk from getting longer.
- catalogue at 390, d70bcf52: "الفرع · صيدلية النور" inside the branch control, and "لا نتائج لهذا
  البحث" in the filtered empty state at the new type step.
- receivables at 390, ddfcc4c5: GOOD NEWS - "كل المديونيات مسددة. لا يوجد ما يُحصّل الآن", one line,
  no action offered, fits at 390.
- returns at 390, ee700988: WRONG STATE for returns.empty (it opens on the create tab) but it settles
  a different question: the invoice field carries the PATTERN `INV-YYYYMMDD-NNNN`, not a sample
  invoice number dressed as data. A frame can be wrong about the claim it was shot for and still
  settle another.

## C2. Already captured, for reference

- shift-close dialog, three states, from a checkout of 0bfd3d0: /downloads/ret2 and /downloads/ret3.
- catalogue filtered empty state at the new type step: desktop 329f543a, phone 94aca79e.
- cashier, no session, Egyptian copy: desktop 59b6e2d4.

## D. Open, not captured, waiting on a decision

- Phone branch select: "الفرع · صيدلية النور" inside the control, written but not framed. It needs a
  390 frame before anyone says it works.
- Opening balances: needs a commit that names apps/web/src/app/(app)/inventory/opening/page.tsx.

## Routes derived from the code, not from the file names (replaces the guessed table above)

Twelve STRINGS, not twelve pages. Each row names the file that renders it and the interaction the
frame needs, because a route alone does not reach an empty state: /returns at 390 opens on the
create tab, so its empty history needs a tab click.

| string                                         | file that renders it         | route          | interaction to reach the state                                                                                                                      |
| ---------------------------------------------- | ---------------------------- | -------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| returns.empty                                  | (app)/returns/page.tsx       | /returns       | click the "سجل المرتجعات" tab                                                                                                                       |
| receivables.empty                              | (app)/receivables/page.tsx   | /receivables   | none if nothing is outstanding                                                                                                                      |
| finance.expenses_empty                         | (app)/finance/page.tsx       | /finance       | no filters, no expenses                                                                                                                             |
| finance.expenses_empty_filtered                | (app)/finance/page.tsx       | /finance       | a filter that matches nothing                                                                                                                       |
| prescriptions.empty                            | (app)/prescriptions/page.tsx | /prescriptions | none                                                                                                                                                |
| controlled.empty                               | (app)/prescriptions/page.tsx | /prescriptions | the controlled tab                                                                                                                                  |
| compliance.empty_filtered / \_ereceipts / \_tt | (app)/compliance/page.tsx    | /compliance    | each of the three tabs                                                                                                                              |
| alerts.empty                                   | (app)/alerts/page.tsx        | /alerts        | a status filter that matches nothing                                                                                                                |
| notifications.empty                            | (app)/notifications/page.tsx | /notifications | none                                                                                                                                                |
| shortages.empty                                | (app)/shortages/page.tsx     | /shortages     | a filter that matches nothing                                                                                                                       |
| purchases.empty                                | (app)/purchases/page.tsx     | /purchases     | none                                                                                                                                                |
| tills.empty                                    | (app)/tills/page.tsx         | /tills         | NOT the gateway status page: the gateway card renders first when the gateway is closed, so the list state needs the gateway open or a different tab |
| inventory.empty                                | (app)/inventory/page.tsx     | /inventory     | a branch with no stock                                                                                                                              |
| parked.empty                                   | components/parked-sales.tsx  | /pos           | no parked sales; the panel must be open                                                                                                             |
| reports.empty_range                            | (app)/reports/page.tsx       | /reports       | a range with no movement                                                                                                                            |
| trust.review.empty                             | (app)/catalog/trust/page.tsx | /catalog/trust | the review tab                                                                                                                                      |
| trust.coverage.empty                           | (app)/catalog/trust/page.tsx | /catalog/trust | the coverage tab                                                                                                                                    |

Frames captured but not yet read prove nothing. A route that renders a different page than the one
the string lives on (see /tills) is the same failure as a branch name standing in for a commit.

## The pack header (every pack, from here on)

Beside commit, port and serverPid, each frame states whether it was read WITH ROWS or EMPTY.

AN EMPTY READ IS NOT A PROOF OF A COLUMN. A tab read empty proves its empty state and says
nothing about its table. Six weeks from now nobody will remember which was which unless the pack
says, so the pack says.

frame | route | state | commit | port | pid | build: disk=<id> served=<id> | rows|empty | sha256

The build line is not decoration: a pid says something answered, a commit says what you believe you
built, and the two build ids say whether the thing that answered is the thing you believe you built.

A table that has only ever drawn empty has never been wrong yet. Name that in the pack too:
`never drawn` is a different fact from `drawn and clean`.

EVERY FRAME CARRYING NUMBERS CARRIES ITS ARITHMETIC. Rows and empty say whether the table drew;
the arithmetic says whether it computes. A table that lays out correctly while computing wrongly
looks perfect and is the failure nobody catches, so the pack shows the sum: the units times the
price, the lines against the total, the total against the KPI card. Written after the sales
top-items pack proved 30 x 2.05 = 61.50, 2 x 25.00 = 50.00, and 61.50 + 50.00 = the 111.50 the
card shows - which is what made that frame evidence rather than a screenshot.

## Fixture scenarios (apps/web/harness/fixtures/scenarios.mjs)

The states that need data rather than an interaction. Each is callable by name, each says what it
needs, each says how it is torn down, and `run` REFUSES a scenario with no seed instead of staging
something plausible. Seeding goes at the API and the database, never through the UI.

Implemented: sales.top_items (seed_sales_top_items.py, run inside the shoot with REAL_PRE).
Not yet: pos.stock_unknown, pos.alternatives_empty, pos.ddi_no_approved, pos.ddi_identity_missing,
pos.expired_batch, returns.not_exchangeable, pos.printer_missing.

Two instrument facts learned building the first one, both of which cost an hour:

- The CSRF token is the pharmaos_csrf COOKIE, echoed in X-CSRF-Token. A script that reads only the
  login JSON passes on some routes and gets E-AUTH-004 on others, which looks like a permission bug
  in the product and is a bug in the fixture.
- Repeated logins from a script trip a 429 rate limiter within a handful of captures, and the
  error arrives as a raw HTTPError with no explanation. The fixture reuses the shoot's session
  instead of logging in itself.
- The API served from the queue tip (/tmp/apisrc) is AHEAD of the rehearsal device's schema:
  medication_batches.damaged_quantity arrives in supabase/migrations/20261218000100 and the device
  did not have it, so every stock write returned 500 E-SYS-001 and the sale returned 503
  "database is not responding". Apply that migration to the device before seeding stock, or the
  failure looks like a server bug.
  The exact filename is /tmp/apisrc/supabase/migrations/20261218000100_return_item_condition.sql.
  It exists on the queue line only: this tree carries 137 migrations and not that one (nor
  20261217000100_medication_name_key_collapses_whitespace.sql), so the number is free HERE and
  taken on the queue line.

- REAL_JS IS SPLIT ON `||`. An expression containing a logical-or - the most natural way to write a
  fallback in JavaScript - is cut into fragments, each evaluated on its own, and the shoot prints
  `js: undefined` with no error at all. It reads exactly like a page fault. Use `??` or restructure.
  The POS sale driver in fixtures/drive_pos_sale.js carries this note at the top for that reason.

- A REAL_JS PAYLOAD THAT STARTS WITH `//` COMMENTS DOES NOT EVALUATE. The driver file is kept
  readable with a comment block at the top, and passing it whole printed `js: undefined` with no
  error until the comments were stripped (`grep -v '^ *//' file`). Keep the comments in the file and
  strip them at the call site.

## Creating a record the screen cannot use

Two seeds hit the same wall in one evening, and the next lane will hit it too:

- A medication created straight through POST /medications has NO packaging level, so it cannot be
  received, priced or ordered. A seed that takes the first drug in the list may take one that a
  purchase order cannot use; seed_purchases_with_rows.py walks the list until it finds one that can
  actually be ordered.
- A shortage created from free text has no medication_id, and PATCH /shortages does not accept one,
  so the row can never be linked to the catalogue. The screen can only say why it has no act.
  Both are the same shape: the API accepts a combination the screens have no way to resolve. A screen
  is not a constraint - anything that talks to the API directly never passes through it.

## The instrument tells a plausible story: two more faults

- A STALE SERVER SERVES THE OLD BUILD AND EVERYTHING LOOKS NORMAL. The process is alive, the port
  answers, the page renders, and the frame documents code that is not in the tree named in its own
  header. Kill by listening port (`lsof -ti:3100 | xargs -r kill`), wait for the port to close, and
  then prove which build answered: real-shoot.sh now prints `build: disk=<id> served=<id>` by
  comparing .next/BUILD_ID with the id the served page names. A page that does not name one says so
  rather than passing.
- A SETTLE IS NOT A WAIT. Three and a half seconds sometimes captures the empty state, and an empty
  frame reads as a clean page. Wait for the rows, not for the clock: a frame is ready when the thing
  it is evidence about is on screen.

## H. The oversell variance states (compliance, third tab: فروق الرصيد)

The screen answers "what do I go and count". Every row below is a named state in `harness/states.mjs`
with its own assertion, and a state whose assertion does not hold writes no frame.

| state      | how to reach it                           | proves                                                                                                                                                                                                                                       |
| ---------- | ----------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| OVdefault  | `?query=` unset                           | three real rows: one partly returned (sold 367, returned 4, outstanding 363, value 782.00), one with no cost source, one with no cashier; the summary line carries the totals; medicine, invoice and shortfall read without opening anything |
| OVloading  | `?query=oversell-loading`                 | the page is WAITING - the spinner carries `data-ov-loading` and the assertion requires it, because "no rows and no error" is satisfied by a blank panel                                                                                      |
| OVerror    | `?query=oversell-error`                   | the failure sentence and its retry control                                                                                                                                                                                                   |
| OVnomoney  | `?query=oversell-nomoney`                 | a caller without the financial permission: the money keys are absent rather than zero, the value column is gone, and the hidden-for-your-role note is present                                                                                |
| OVmany     | `?query=oversell-many`                    | 25 rows and a pager naming the range, "1 to 25 of 26"                                                                                                                                                                                        |
| OVmany2    | `?query=oversell-many`, then click التالي | page two actually LOADS: one row, range starting at 26, next disabled. A pager frame proves the pager renders; this proves the request carried `skip`                                                                                        |
| OVnegative | `?query=oversell-negative`                | a negative figure inside right-to-left text: the minus is the first character as written, no figure ends with one, and the cell computes direction ltr                                                                                       |

**OVnegative is a fixture the product cannot produce.** `outstanding = shortfall - shortfall_returned` is
unclamped in the SQL and in the item builder, so a negative is representable, but the only route to it is
returning more units than the line recorded as unbatched, and `return_service.py:598-604` refuses that under
a row lock with a 409. No pharmacy can reach this row. It exists to prove the isolation rather than argue it
from four `dir="ltr"` attributes, and nobody may read the frame as a state a pharmacy can be in.
