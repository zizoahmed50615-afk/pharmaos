# Arabic counted nouns: a census, 19 Dec
## The decision this census exists to carry

**The client owns a table keyed by the singular unit name it already receives** - «علبة» -> علبة / علبتان / علب / علبة, and the same for شريط and قرص. Not an API change: a unit code is a schema change, a client mapping and a data migration, and these four rows are the only place it bites today.

**The unknown case renders the numeral and the name unchanged and reports the unknown unit once per session.** That is the part that matters: the failure mode of a lookup table is a name nobody added, and a silent mis-inflection is how it goes unnoticed.

Written as a decision, not a fallback list. When the API eventually sends a code, the table moves and the call sites do not - which is the whole reason it is client-side now.

**Order that follows from it:** the table, and `pos.alternatives_line_facts` in the same commit because the table is what makes that fix correct rather than a second guess; then the four POS rows, because a lane fixing them against a helper with no unit nouns will either hardcode the noun per row - the defect the helper exists to remove - or leave them.

## The pattern to copy

`lib/alert-message.ts` is the model, and it is why every alert duration is right while the POS quantity is not: one place builds the phrase, every template inherits it. `{hours}`, `{days}` and `{window_minutes}` never reach a sentence raw, and the oblique case is decided once, where the sentence's grammar is known.

Question: where does a numeral meet a noun without going through `counted()`? Not a fix list - a census, so each page's own round can act on its own rows.

Method: every i18n value with a placeholder adjacent to Arabic text (94 across the seven branches), then the call site of each, then the renderer for the alert family (`lib/alert-message.ts`, which builds durations centrally). Classified as the three cases the inventory screen demonstrates: a counted noun (agreement applies), a label with a count (no agreement), or a phrase where the helper is applied to the wrong token.

## Counted noun, raw number: defects

| branch | site | string | renders at 2 |
| --- | --- | --- | --- |
| licence, pos, home, inventory | `pos/page.tsx:2421` `pos.insufficient_stock_line` | «المطلوب {asked} {unit}، المتاح الصالح {available} {unit}» | «المطلوب 2 علبة» |
| licence, pos, home, inventory | `pos/page.tsx:2415` `pos.insufficient_stock_line_converted` | same shape with `smallest`/`smallestUnit` | «2 علبة» |
| pos, home, inventory | `pos/page.tsx:2979` `pos.insufficient_stock_line_small` | «المطلوب {asked} {unit} ({askedSmallest} {smallestUnit})…» | «2 علبة» |
| licence, pos, home, inventory | `pos/page.tsx:3386` `pos.oversell_facts` | «المطلوب {asked} {unit}، المتاح {available} {unit}» | «2 علبة» |
| all seven | `tills/page.tsx:833` `tills.printer_test_boxes` | «الورقة ناقصة: {count} حرف غير موجود» | «2 حرف» - and `CHARACTERS` exists in the helper, unused here |
| all seven | `i18n` `alerts.msg.missing_location`, rendered by `alert-message.ts` | «يوجد {count} من الأصناف بمخزون بلا مكان مسجل» | «يوجد 2 من الأصناف» |
| all seven | `i18n` `alerts.msg.tt_report_failed` | «أحداث تتبّع فاشلة بعد أكثر من {retries} محاولات» | «بعد أكثر من 2 محاولات» |
| all seven | `catalog/trust/page.tsx:642` `trust.coverage.axis_all` | «مكتمل في {present} من الأصناف» | «مكتمل في 2 من الأصناف» |

The four POS rows share one cause and it is structural: `unit: l.unitName` is a free string from the API, and the helper has no noun table for pack units - `PACKS` is the generic «علبة». So the four-band rule cannot reach any `{qty} {unit}` site until there is either a unit-noun table or a stated rule that a unit name is invariant.

## Helper applied to the wrong token: a double noun

`pos/page.tsx:2542` `pos.alternatives_line_facts` - «المطلوب: {qty} {unit} · إجمالي السطر: {total}», called with `qty: counted(qty, PACKS)` **and** `unit: cart[altLine].unitName`. `counted` already returns the noun, so this renders «المطلوب: علبتان علبة». It is the inverse of the rows above: the helper was reached for, on the number, while the noun still came from the unit name.

## Label with a count: correct, listed because they look like counts

`inventory.held_units` («قيد الفحص {count}»), `pos.ledger_negative`, `tills.line_registry_invalid`, `tills.counts`, `setup.catalog.quarantined` / `deduped` / `conflicts`, `variances.summary`, `alerts.msg.ereceipt_rejected`, `alerts.msg.ereceipt_backlog`, `alerts.msg.auth_login_failed_account` / `_ip`, `alerts.msg.authz_denied_burst`, `trust.coverage.axis_missing`, `catalog.arabic_coverage`, `common.page_range`, `alerts.showing_range`, `setup.step_of`, `alerts.msg.low_stock`, `alerts.msg.expiry_*`, `alerts.msg.inventory_drift`, `receivables.available_with_unapproved`, `inventory.shelf_showing_of`.

## Already right, and worth naming as the convention

- `cashier.till_z_unattributed` - `n: counted(sessions, SHIFTS)`, with a render test asserting it at 2.
- `pos.stock_unknown_banner` - `counted(lines, LINES, 'ar', 'oblique')`, with the comment that «من رصيد» is a genitive position.
- `pos.draft_offer`, `pos.pay_summary` - `counted(..., LINES)`.
- `account.password.hint` and `account.password.too_short` - `counted(n, CHARACTERS)`.
- Every alert duration - `hours`, `days`, `window_minutes` are routed through `counted` with the oblique case inside `alert-message.ts`, so «أكثر من 3 ساعات» and «منذ يومين» are right in every sentence that uses them.

## What this does not cover

The receipt and any server-rendered copy (the API builds alert params, not sentences), and `pos.alt_reduce_to` / `pos.alt_reduce_to_money`, which exist in the catalogue on three branches but whose call site is not in `pos/page.tsx` - check before touching them.
