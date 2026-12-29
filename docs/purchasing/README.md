# Purchasing: the two specifications

Two documents, both in Arabic, both written as **specifications to deliver**. Neither describes
what this product already does, and neither establishes that any table, function or screen it
names exists. A migration written from either of them before the audit below is a migration
written against a document rather than against the product.

| File                                       | What it is                                                                                                                             | Origin                                                             |
| ------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------ |
| `2026-12-24-smart-purchasing-report-ar.md` | An engineering and strategy report: the data structure, how it is collected, analysed and turned into purchase decisions. Version 1.0. | Sent by Mostafa on 24 Dec 2026 (Telegram, 19:36), landed verbatim. |
| `2026-12-24-smart-purchasing-study-ar.md`  | The longer study of the same system, draft 1 dated 15 Dec 2026, prepared with Claude.                                                  | Sent by Mostafa on 24 Dec 2026 (Telegram, 19:36), landed verbatim. |

**Verbatim, unedited.** Any correction belongs in a separate document that says what it corrects
and why, so that the specification he sent and this product's answer to it stay distinguishable.

## What the documents ask for

To turn the pharmacy's operating data into purchase decisions that can be explained, reviewed and
approved: avoid stockouts; cut money frozen in excess and slow-moving stock; cut waste from expiry
and damage; forecast demand **with a confidence figure and its data limits**; compare suppliers
after discounts, bonus and lead time; distribute a budget by priority and constraint; explain every
recommendation; record the decision and its outcome; and learn by comparing the forecast with the
actual demand.

Two rules govern the build. The engine **reads** sales, stock, supplier, purchase and finance data
from their own sources and never creates a competing copy - it is a read-and-analysis layer whose
derived results carry their source, their date and their rule version. And it **proposes**; the
purchase request, purchase order, financial commitment, receipt and stock update stay in the
ordinary purchasing cycle with the ordinary permissions.

## What not to assume

The documents list their own limits, and they apply here: that the tables exist; that a supplier
has an API; that sales reflect real demand when an item was out of stock; that every item has
enough history; that the lowest price is the best offer; that financial reports mean the accounting
is complete; that multi-branch or sync works because it is documented.

## The audit this directory waits for

The first document's own opening section requires an audit before any implementation: for each
entity, service and screen it names, what exists in this tree at file:line and what is missing -
per-item per-branch historical demand, available and projected stock, forecast plus safety stock
plus reorder point, batch and expiry and open supply, supplier offer comparison with effective
cost, budget allocation, explained recommendations with approval, and outcome tracking against the
forecast.

That audit has not been written yet. Until it is, treat every name in these two files as a
proposal.
