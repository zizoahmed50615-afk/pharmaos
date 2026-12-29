# Importing the Egyptian catalogue

Two import paths exist in the API, and they are not interchangeable.

## `catalog-import` — the right path for a reference catalogue

```
pharmaos-api catalog-import --file catalog/import/egyptian-catalogue-seed.csv --price-source eg-drugs
```

- Reads `seed_service._COLUMNS`: `commercial_name_en, commercial_name_ar,
scientific_name, manufacturer, drug_class, route, price_egp`. That is exactly the
  column set of this CSV.
- Each row becomes one medication, one level-1 (علبة) sellable packaging at
  `price_egp`, and one price-history row.
- Idempotent on the trade name: re-running skips rows that already exist, so the
  same file is also the monthly price refresh (`--update-prices`).
- Batched Core inserts: the module documents 25k rows in seconds.
- 27,617 rows in this file; 27,616 carry a price; 27,092 carry a manufacturer.
- After inserting, it calls `ddi_service.sync_medications_ingredients_batch`, which
  resolves ingredient links from `scientific_name` against the DDI runtime dataset's
  ingredient names. With this repo's ingredient spine that index has 2,168 names
  instead of the 4 in the test fixture.

## `catalog-workbook` — the pharmacy's own inventory, not a reference catalogue

```
pharmaos-api catalog-workbook --file <inventory.xlsx> --dry-run
```

- Reads an `Inventory_Import` sheet with the 18 workbook columns plus an optional
  `QA_Audit` ledger, then runs source → normalize → dedupe → validate → review →
  approve → release.
- Rows without a manufacturer are quarantined (`no_licence_holder`): 525 of the
  27,617 rows here would land in quarantine.
- It is designed for a pharmacy's stock list where every fact deserves a review
  decision. Pushing a 27k-row reference catalogue through it produces a six-figure
  fact-review queue, which is why the seed path above is the recommended one.
- A workbook can be generated from the same build if one is ever needed:
  `build_catalogue.py --workbook catalog/import/egyptian-catalogue.xlsx`.

## Before either path

1. Put `egyptian-medications.jsonl` and `global-ingredients.jsonl` in the DDI runtime
   dataset directory (`DDI_DATASET_DIR`), and add the two files to that release's
   checksums and to `installer/ddi-runtime-release.json` when the dataset is next cut.
2. The catalogue data is offered as CC BY 4.0 by its uploader and clearance for a
   paid product is pending (see `catalog/README.md`, "Licence"). The About page
   credits surface must ship with it either way: it is the condition of the offer
   being relied on.
