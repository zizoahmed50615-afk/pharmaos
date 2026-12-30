# The cutover export format (v1)

What a pharmacy's old system hands over on the day it switches to PharmaOS, and
what the importer (`services/cutover_format.py` + `services/cutover_import.py`,
run as `pharmaos-api import-cutover`) does with it.

Status: **built and proved against a synthetic file; not yet validated against a
real pharmacy export.** That is a known limit with a reason, not a blocker: see
"Known limits" at the end and `DECISIONS.md`, and "What a real export would prove"
for what a real file would settle that no synthetic one can.

Plan part 7 (الترحيل على ملف حقيقي) is closed as far as a machine can close it:
the run is the three steps below, every rejected row carries its Excel row, the
reconciliation is at the batch level (count, expiry, cost) and reads the shelf
back, a new exporter is a saved map rather than code, prior periods land as
opening balances with no invented sale, and a lot that arrived from the old system
can be returned to its distributor. What remains open is the file itself, and it
is written into the launch gate's list of what is not closed rather than hidden.

## Why a workbook and not JSON

A pharmacy leaving a Windows-era system arrives with an Excel workbook printed by
that system: one sheet per list it keeps, a header row on row 1, quantities
counted in **packs** because that is how a shelf is counted ("3 boxes of
Augmentin 1g"), and Arabic where the pharmacist typed Arabic. Asking the pharmacy
for JSON means asking them to write a program. This format is the shape their
system already produces; the importer is what bends.

Column names are matched through an alias table (`ITEM_COLUMNS` and friends in
`cutover_format.py`) after normalising case, spaces, underscores and punctuation.
So `Trade Name`, `trade_name` and `TRADENAME` are the same column, and the second
pharmacy's exporter spelling things differently costs a line in that table, not a
new importer.

## The workbook

Five sheets. `Items` is required; the rest are optional. A workbook without
`Items` is refused as a whole (`E-VAL-001`), because no row could be read.

| Sheet              | Required | What it is                                                       |
| ------------------ | -------- | ---------------------------------------------------------------- |
| `Items`            | yes      | one row per **lot** on the shelf, plus items with no stock       |
| `Customers`        | no       | who owes the pharmacy money                                      |
| `Suppliers`        | no       | who the pharmacy owes money, when the file has no invoice detail |
| `SupplierInvoices` | no       | the outstanding invoices, one row each                           |
| `OpeningBalances`  | no       | the branch's own five opening figures, one row per side          |
| `ExportInfo`       | no       | who produced the file, when, and for which branch                |

### `OpeningBalances` (plan ٥.١٤)

The branch's opening position, one row per side: `customer`, `supplier`, `cash`, `stock`, `capital`.
Columns `Side`, `Amount`, `Status`, `ApprovedAt`, `Note`. The three operational sides name no party
and post no ledger entry - they are figures the branch states about itself, and their entries are row
١١.٩ - so importing them records DRAFTS that the owner signs on the opening-balances screen, which is
also the screen that refuses a capital figure disagreeing with cash + stock + customers - suppliers.
A side the branch has already stated is skipped rather than overwritten: a handover is not an edit of
a signed position.

This is the sheet PharmaOS itself writes (`services/cutover_export.py`), so a branch can be exported
and read back. That export carries an `Items` sheet with headers and no rows: the format refuses a
workbook without one, and "this file carries no stock lines" is a fact worth stating rather than a
file worth refusing.

Row numbers in every message are the numbers Excel prints in the gutter: the
header is row 1, so the first data row is row 2. The same number is stored on the
item as `medications.source_row`, so a pharmacist looking at a wrong item three
weeks later can point at the line in their own spreadsheet.

### `Items`

| Column        | Required                | Meaning                                                                                 |
| ------------- | ----------------------- | --------------------------------------------------------------------------------------- |
| `ItemCode`    | no                      | the pharmacy's own item code; carried through, used in the report                       |
| `TradeName`   | **yes**                 | the item name, in Latin script, as their system prints it                               |
| `TradeNameAr` | no                      | the Arabic name, if their system keeps one                                              |
| `Barcode`     | no                      | the pack barcode as printed. Blank is normal and is stored as blank                     |
| `PackSize`    | no                      | how many counting units one pack holds (tablets in a box, ml in a bottle)               |
| `PackUnit`    | no                      | the name of that counting unit (`tablet`, `capsule`, `ml`)                              |
| `Qty`         | **yes**                 | quantity on hand **in packs**; decimals allowed for an opened box; `0` is a real answer |
| `CostPrice`   | required when `Qty` > 0 | cost of **one pack** in EGP                                                             |
| `RetailPrice` | no                      | the pack's retail price; recorded in the report, not written (see limits)               |
| `BatchNo`     | required when `Qty` > 0 | the lot number printed on the carton                                                    |
| `Expiry`      | required when `Qty` > 0 | `YYYY-MM-DD`, `DD/MM/YYYY`, `DD-MM-YYYY` or `MM/YYYY`; year in 2000-2100                |
| `Shelf`       | no                      | their shelf or bin label                                                                |
| `Supplier`    | no                      | the distributor that supplied this lot                                                  |

Four decisions inside that table are worth stating, because each one is a place a
careless importer loses a pharmacy's money:

1. **One row per lot, not per item.** A shelf holds the same medicine in several
   lots with different expiries and different costs. That is what decides FEFO
   and the stock valuation on day one, so the file has to carry it, and the
   product already stores stock that way (`medication_batches`).
2. **Quantity is in packs, with the pack size beside it.** A pharmacy counts
   boxes. A system that stores quantity without the pack size cannot answer "how
   many tablets are on that shelf" and cannot notice when the pack changes.
3. **`MM/YYYY` resolves to the last day of the month.** A box printed `05/2027`
   is good until the end of May. Resolving it to the 1st would expire stock a
   month early and take it off the shelf before the pharmacy would.
4. **A blank barcode is a blank barcode.** The placeholder values real exports
   carry (`12345678`, all zeros) are stored as absent by the existing classifier
   (`pilot_import.usable_barcode`), because a fake barcode is a scan that will
   match the wrong medicine one day.

### `Customers`

| Column    | Required | Meaning                                                                      |
| --------- | -------- | ---------------------------------------------------------------------------- |
| `Name`    | **yes**  | the name on the account                                                      |
| `Phone`   | no       | used first to match an existing customer, so a rename does not create a twin |
| `Balance` | no       | what they owe on the switch day; positive = they owe the pharmacy            |
| `Notes`   | no       | free text, kept in the file, not imported                                    |

A row with no `Balance` is counted as **unanswered**, never as zero: "owes
nothing" and "the sheet had no figure" are different facts, and this is the number
the sign-off compares against.

### `Suppliers`

| Column    | Required | Meaning                                                                  |
| --------- | -------- | ------------------------------------------------------------------------ |
| `Name`    | **yes**  | the distributor                                                          |
| `Phone`   | no       | contact, stored when present                                             |
| `Balance` | no       | what the pharmacy owes them; positive = we owe; negative = we paid ahead |
| `Notes`   | no       | not imported                                                             |

### `SupplierInvoices`

| Column        | Required | Meaning                                                                  |
| ------------- | -------- | ------------------------------------------------------------------------ |
| `Supplier`    | **yes**  | the distributor, matched to `Suppliers` by name; created if absent       |
| `InvoiceNo`   | **yes**  | the distributor's own invoice number; stored in the ledger's `reference` |
| `InvoiceDate` | no       | when it was issued; recorded in the entry's note                         |
| `DueDate`     | no       | when it falls due; recorded in the entry's note                          |
| `Amount`      | **yes**  | what is still outstanding on it; must be > 0                             |

**Two shapes, one rule.** A supplier with rows here is posted **one ledger entry
per invoice**, so the debt can be paid and disputed invoice by invoice. A supplier
with only a balance on the `Suppliers` sheet is posted as **one opening balance**.
When the file gives both, the invoices are what is posted and any difference from
the declared balance is reported under `declared_vs_invoiced` - the two numbers
came out of the same system, so one of them is wrong and the operator can say
which. A supplier named only on an invoice is still created: a pharmacy that owes
money has that distributor.

### `ExportInfo`

Key/value rows. `System` and `ExportedAt` are read and recorded with the run;
`Branch`, `Currency` and `RowCount` are kept as provenance and never acted on.

## What the importer does with a row

Every row is classified before anything is written, by the same function the write
path uses, so a dry run and a live import cannot disagree about what a row means.

- **Accepted** - it becomes an item (created, or linked to a catalogue item by
  exact barcode or exact normalised name) and, when it carries stock, one batch
  received through `inventory_service.receive_batch` with
  `reference_type="pilot_import"`. It is auditable in `stock_movements` exactly
  like a received purchase order.
- **Rejected** - reported with its sheet and row number, and skipped. The rest of
  the file still imports. Reasons: `no_name`, `quantity_missing`,
  `quantity_unreadable`, `negative_quantity`, `batch_missing`, `expiry_missing`,
  `expiry_unreadable`, `expiry_hijri`, `expiry_implausible`, `cost_missing`,
  `cost_unreadable`, `negative_cost`, `pack_size_invalid`, `no_supplier`,
  `no_invoice_number`, `amount_missing`, `amount_unreadable`,
  `invoice_not_outstanding`, `balance_unreadable`, `invoice_date_hijri`,
  `invoice_date_implausible`, `invoice_date_unreadable`, `due_date_hijri`,
  `due_date_implausible`, `due_date_unreadable`.

  Two of those reasons exist because the alternative was a value ACCEPTED with the
  wrong meaning, which is worse than a rejection. `expiry_hijri` is a cell carrying
  a Hijri marker (a Hijri month name, `هـ`, `AH`): its year is not a Gregorian year.
  `expiry_implausible` is a date outside 2000-2100, which is what a Hijri year read
  as Gregorian produces: 1447 lands six centuries in the past, and the lot then
  reconciles cleanly because the file and the shelf agree on the wrong date. And a
  number written the other way round (`1.234,50`, or a lone `12,5`) is refused with
  the pattern named instead of being read as 1.2345; the correct Egyptian forms
  (`1,234.50`, `1,234`, `1234.50`) still import, and both directions are tested.

  The supplier invoice dates get the same six reasons, and for a sharper reason:
  those dates are kept in the opening-balance line's `note` ("carried over: dated
  ..., due ..."), and the note is where a person later reads a date as fact, because
  there is no per-invoice due-date column and ageing an old debt means reading it. A
  Hijri `InvoiceDate` parsed as the year 1447 would not lose a detail, it would plant
  a wrong fact in the only place that fact is kept. A BLANK date cell still imports:
  the columns are optional, and "the file gave no date" is not a date we invented.
- **Recognised** - the lot is already on this branch (same item, lot number and
  expiry), so it is **not** received again. That is what makes a corrected file
  safe to re-run; a corrected _quantity_ for an existing lot is a stock
  adjustment, not this import.

### Packs become the item's smallest unit

Batches are stored in the item's smallest unit everywhere in the product, so the
conversion is not cosmetic:

- the item has a packaging chain deeper than the pack (a box of tablets): one
  pack is `PackSize` units, and the quantity lands as `Qty x PackSize`;
- the item is a single level (the pack is what you sell): the pack **is** the
  smallest unit, and the quantity lands as `Qty`;
- **the pharmacy's pack size wins over the catalogue's when they disagree**, and
  the disagreement is reported with both numbers and both totals. Their shelf
  holds what they counted; a 3-box lot of 30s is 90 tablets whatever our catalogue
  believes a box of that name contains. The flag matters because the same name at
  a different pack size is either a different pack (the price per box is wrong) or
  a different medicine (the link is wrong).
- when the file names no pack size for an item whose catalogue pack is deeper than
  the pack, the catalogue's pack content is used and the row is listed under
  `pack_size_assumed` rather than silently converted.

### Opening balances post once per branch

A corrected file is re-uploaded to land the rows the operator fixed. The lots are
recognised by (item, lot, expiry) and not received again; the money side is
guarded the same way, because posting a branch's opening balances twice doubles
what every customer owes and every distributor is owed. If the branch already
carries `opening_balance` entries, the customer and supplier passes are **skipped
and counted** - `skipped_existing_opening_balances` in the report - rather than
refusing the run, because the corrected stock rows are the reason for the re-run
and refusing would block the fix. The stock figure on such a run is what that run
received, not the whole shelf, and the report says so.

### One import at a time

The product allows one catalogue import per device at a time, and a cutover is a
catalogue import. A job that a crash or a killed process left `running` will
refuse the next one, with a message naming the job that is holding the slot -
that rule is correct (two concurrent imports fight over the same items), and the
refusal is the operator's cue to clear it, not a mystery to work around. The boot
path closes such rows automatically; `catalog_import_jobs.mark_interrupted` is
what does it, and the test fixture for this path calls the same function rather
than assuming a clean table.

### One transaction

The whole cutover is one transaction: a failure at row 9,000 leaves the shelf
exactly as it was. The `catalog_import_jobs` row is the record of the run - file
name, sha256, counts, the opening snapshot the sign-off compares against - and the
file fingerprint makes a second run of the same file a refusal, not a doubled
shelf.

## The run: plan, then execute, then read the report

Three commands, in this order. The first one writes nothing, and the number the
pharmacist checks against his own book is in it.

```
pharmaos-api import-cutover --file pharmacy-export.xlsx --switch-date 2026-12-16 \
    --dry-run --report 01-plan.json          # what WOULD happen, row by row
pharmaos-api import-cutover --file pharmacy-export.xlsx --switch-date 2026-12-16 \
    --report 02-run.json                     # one transaction; the shelf changes
pharmaos-api import-cutover --file x --list-maps
```

The plan and the run classify every row with the same function, so they cannot
disagree about what a row means. The plan prints the file's own totals - stock at
cost, what customers owe, what distributors are owed - because that is the figure
the owner holds in his hand before anything is written. It also prints every lot
it would create, bucketed by expiry month, so a pharmacist can see that the
Augmentin in the file is the Augmentin on his shelf.

## The report

`--report path.json` writes the run's own account of itself:

```json
{
  "file_name": "pharmacy-export.xlsx",
  "file_sha256": "…",
  "source_system": "PharmaSoft 6.2",
  "exported_at": "2026-12-15 21:40",
  "switch_date": "2026-12-16",
  "dry_run": false,
  "items": {"accepted": 6, "rejected": 2, "created": 5, "linked": 1, "stock_at_cost": "1104.50", …},
  "customers": {"rows_read": 3, "created": 3, "balance_total": "1590.50"},
  "suppliers": {"rows_read": 4, "balance_total": "7770.00", "invoices": 5, "declared_vs_invoiced": [ … ]},
  "invoices": {"rows_read": 5, "posted": 5, "outstanding_total": "5970.00"},
  "rejected_rows": [{"sheet": "Items", "row": 5, "reason": "negative_quantity", …}],
  "pack_mismatches": [{"row": 3, "catalogue_pack_size": "20", "file_pack_size": "24", …}],
  "lots_already_on_shelf": [],
  "column_map": {"slug": "legacy-v1", "name": "The documented export format (v1)"},
  "reconciliation": {
    "mode": "written",
    "batches": {"file": 5, "shelf": 5},
    "quantity": {"file": "25.000", "shelf": "25.000"},
    "cost": {"file": "1104.50", "shelf": "1104.50"},
    "difference": "0.00",
    "matched": 5,
    "mismatched": [],
    "missing_from_shelf": [],
    "matched_sample": [ {"row": 2, "batch_number": "AU-2401", "expiry": "2027-08-31", …} ],
    "expiry_buckets": {"2025-12": {"file": 1, "shelf": 1}, "2027-08": {"file": 1, "shelf": 1}, …}
  },
  "history": {
    "prior_periods": "stay in the old system; their totals land as opening balances",
    "invoices_before": 0, "invoices_after": 0,
    "invoices_created_by_this_run": 0, "opening_balances_only": true
  },
  "notes": [ … ]
}
```

## Reconciliation is at the batch, not the item, level

An item-level total is not a reconciliation. Three lots of one medicine at the
wrong expiries, or one lot at double the cost and another at half, sum to the
right quantity and the right money while the shelf is wrong - and the wrong expiry
is what FEFO sells first.

So the report names every lot the file carried, by batch number and expiry, with
its quantity in the item's smallest unit and its unit cost, and reads each one
back from `medication_batches`:

- `batches.file` against `batches.shelf` - how many lots the file says, how many
  the shelf holds;
- `quantity` and `cost`, file against shelf, with the money `difference`;
- `expiry_buckets` - how many lots per expiry month on each side;
- `mismatched` - every lot where quantity or unit cost disagrees, with both
  numbers and the Excel row it came from;
- `missing_from_shelf` - every lot the file says and the shelf does not hold,
  named by row. This is the worst outcome of a cutover, so it is a named row and
  not a smaller total.

A dry run has no shelf to read, so it says `"mode": "dry_run"`, gives the file's
side and the expiry buckets, and states in its note that nothing was written. It
does not print a shelf of zeroes that would read like a match.

What the reconciliation cannot do is tell the pharmacy whether its own count is
right: it compares the file with what PharmaOS now holds, and both come from the
same file. That check is the pharmacist's, against his own shelf, and it is the
reason the report is a document he signs.

## Adding an exporter: a map, not code

The reader knows how to read a workbook. The vocabulary of each old system is a
**map**: a JSON file that names the sheets and the columns that system prints. The
documented format above is one map (`legacy-v1`, built in); a second pharmacy's
system is another, and adding it is a review of one data file, not a release.

```
pharmaos-api import-cutover --file their-export.xlsx --draft-map their-system
```

drafts a map from the file's own headers, saves it under
`<data dir>/cutover-maps/drafts/`, and prints every header it could not place.
A draft is deliberately not listed as a map: a half-mapped file would refuse the
very file it was read from. When every header is named, the operator moves it to
`<data dir>/cutover-maps/<slug>.json` and runs:

```
pharmaos-api import-cutover --file their-export.xlsx --map their-system --report run.json
```

The map carries, per sheet, the sheet names to look for (first match wins) and the
header aliases per canonical column, plus any extra date formats the system writes.
It cannot add a column the reader does not know, remove a column no row can be
read without, or change what a row means: those are format decisions with a spec
and a test behind them, and a JSON file that could change them would be a second
importer. `--save-map <slug>` saves the map a run used, so the next pharmacy on
the same system is one flag away.

## Returning goods that arrived before the switch

The first weeks after a switch are when expired stock goes back, and the stock
that goes back is stock the old system received. A purchase return lowers the
payable of the distributor who delivered the lot, so `purchase_return_service`
refuses a lot that names no distributor - rightly, because a return moves money
against a named party. The import therefore records the `Supplier` column on the
lot it creates, and creates the distributor if the file names one that is not in
the product yet; the report counts both under
`items.lots_attributed_to_supplier`.

The old invoice number travels on the credit note's `reason` (for example
"return of a purchase made before the switch, old invoice INV-88213"). There is no
dedicated `legacy_reference` column yet: the document carries it, the ledger line
does not repeat it, and adding a first-class column is a change to the purchasing
documents rather than to the cutover.

## Known limits

1. **Not validated against a real pharmacy export.** The format is the one above,
   and the file it was proved on is synthetic (`tools/make_cutover_sample.py`).
   A real export will contain a column nobody predicted, a date format nobody
   expected, or a sheet that is not a list at all; the alias table and the
   rejection reasons are what make that a review rather than a rewrite. This is a
   limit of the evidence, not a gap in the path: the path is finished and runs
   today.
2. **A created item gets one sellable level: the pack, at the file's retail
   price.** Its batch counts packs, because the pack is its smallest unit. It does
   not get a tablet level: the file prices the box, and splitting that price to
   invent a tablet price is how a 30-tablet box gets sold at a 20-tablet price.
   The pack is created through `catalog_service.upsert_packaging`, not by inserts
   here, so the pack identity, the price version and the provenance row stay the
   catalogue pipeline's. A row with no `RetailPrice` gets no pack, is counted
   under `items.created_without_price`, and is named in the notes: catalogued and
   stocked, not yet something the counter can ring up.
3. **Invoice numbers live in `supplier_ledger_entries.reference`**, with the dates
   in the note. There is no per-invoice due-date column, so ageing an old debt by
   due date means reading the note. A first-class column is a later change, not a
   guess made here.
4. **The importer is a CLI, not a screen.** The upload path that exists
   (`/catalog/workbook-imports`) imports catalogue only, with different
   guarantees; a cutover that also writes customer ledgers and supplier payables
   deserves its own permission and its own screen before a pharmacist can start it
   from the app. `/inventory/opening` exists (the draft-approve-reverse screen the
   opening balances land in); `/inventory/switch` does not, and until it does a
   cutover is run at the pharmacy by whoever is doing the installation.
   **`/inventory/switch` is a Part 8 gap, not a Part 7 one:** it needs a cutover
   permission, an upload route, and a report viewer, and it belongs to the switch
   day rather than to the import machinery.
5. **The old invoice number on a return is text, not a column.** Goods that arrived
   before the switch go back to the distributor on a credit note whose `reason`
   carries the old system's invoice number ("return of a purchase made before the
   switch, old invoice INV-88213"). The document holds it and the payable moves
   correctly, but `supplier_ledger_entries` does not repeat it, so a dispute that
   reaches the ledger line alone has to be traced back through the document. A
   first-class `legacy_reference` column is a change to the purchasing documents,
   not to the cutover, and until it exists this is a limit of the return path and
   not a promise.
6. **No pharmacy has run this on its own export.** The next section says exactly
   what that leaves unproven.
7. **A quantity in a different unit cannot be detected.** If the old system's
   quantity column counts units where this format expects packs, and the file names
   no `PackSize`, the conversion uses the catalogue's pack content or the pack
   itself and the shelf lands wrong by that multiplier. Nothing in the importer can
   tell the difference: both readings are a number. What catches it are the two
   checks around the import - twenty items counted by eye against the pharmacy's own
   list before the first sale, and the pharmacist's signed reconciliation on the
   three figures. A run that reconciles perfectly can still be wrong by this
   multiplier, because the file is the only source for both sides.
8. **Two products sharing one name, with no catalogue barcode, are not split.**
   Both rows land as separate lots (batch and expiry keep them apart), but the item
   link is by barcode first and then by normalised name, so both attach to one item;
   `pack_mismatches` fires only when their pack sizes differ. The same two checks
   catch it, plus that list when the sizes differ. Nothing else does.
9. **Volume is unmeasured on this path.** The run measured here is eight item rows;
   the 33,374-row figure in `docs/pilot-checklist.md` belongs to the catalogue
   import, not to a cutover, and a real shelf of 20,000-40,000 lots has never been
   through it. The reconciliation query is chunked so a large file cannot build a
   statement the driver refuses, but "it is chunked" is not "it was measured".

## What a real export would prove that the synthetic file cannot

The synthetic file is built to contain the awkward rows - a negative count, a
quantity cell reading "12 pcs", a pack size that disagrees with the catalogue, a
lot expired before the switch, a distributor whose declared balance disagrees with
his invoices, an item with no barcode and one with no price. What it cannot
contain is the thing that actually breaks an importer: a system nobody has seen.

A real export would settle, and only a real export can:

1. **The vocabulary.** Whether the sheets and headers of the systems Egyptian
   pharmacies actually run (SQL Server Express, Access, Firebird front-ends) are
   covered by the aliases, or need a map. The alias table is a prediction; a real
   file is the answer. The map path above is what turns that answer into one data
   file instead of a rewrite, but the first real file will still produce a list of
   headers somebody has to name.
2. **The export itself.** Whether the old system can produce one coherent workbook
   at all, or hands over six reports with different row counts that must be
   reconciled against each other before they are reconciled against PharmaOS.
3. **The units.** Whether the quantity column is really in packs for that system,
   and whether its pack size means what this format assumes. Every conversion in
   the importer rests on that reading; on a real file it is checked against a
   shelf.
4. **The money.** Whether the declared balances are what the pharmacy believes
   they are, on the day it signs. The synthetic file's totals are internally
   consistent by construction; a real one is where a 5,970 that should be 5,970.50
   appears, and where the sign-off has to be a person's decision.
5. **The dates.** Whether expiry dates survive the export at all, in which format,
   and whether the old system stored them as dates or as text. `MM/YYYY` resolving
   to the last day of the month is a decision; whether that format occurs, and
   whether the day-of-month the system wrote is meaningful, is a fact about their
   file.
6. **Volume and time.** A real shelf is 20,000-40,000 lots, not eight rows: whether
   one transaction of that size commits in the window the pharmacy can be closed,
   and whether the report is readable at that length, is measured only there.
7. **The pharmacist.** Whether the rejection list is something a person can act on
   in their own spreadsheet, which is the whole design of the row numbers, and
   whether the reconciliation means anything to the person signing it.

None of these is closed by a green synthetic run, and the launch gate says so in
those words rather than treating a passing test as evidence about a customer.
