# Egyptian catalogue and ingredient spine

Built 13 December 2026 from **eg-drugs** (offered as CC BY 4.0) with ingredient identity from
**RxNorm** (public domain, via the public RxNav API). Nothing here is human-reviewed:
every mapping carries the confidence and the method that produced it, and `reviewed`
is `false` everywhere.

## Files

| File                                 | Size                | What it is                                                                                                                                                              |
| ------------------------------------ | ------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `egyptian-medications.jsonl`         | 27,617 rows, 6.3 MB | the runtime identity map the DDI service reads: `medication_id`, `trade_name_en`, `ingredient_ids` (`ing_rxcui_*`), `ingredient_mapping {confidence, status, reviewed}` |
| `global-ingredients.jsonl`           | 2,168 rows, 0.4 MB  | the ingredient spine those ids point at: `ingredient_id`, `rxcui`, `name`, source                                                                                       |
| `import/egyptian-catalogue-seed.csv` | 27,617 rows, 4.2 MB | the 7-column CSV `pharmaos-api catalog-seed` reads (`seed_service._COLUMNS`)                                                                                            |

Regenerate all of it with `tools/catalog-egypt/` (see that README). The build is
deterministic and takes about 4 seconds for the full 27,617 rows.

The build also writes a `coverage.json` next to its output. It is not committed: the copy that
used to sit here reported resolution methods no code in this tree produces, so it could not be
regenerated from the resolver that ships beside it. The next real build writes the numbers it
actually measured.

## Measured coverage

| metric                                                                    | value                      |
| ------------------------------------------------------------------------- | -------------------------- |
| products                                                                  | 27,617                     |
| with a price                                                              | 27,616 (100%)              |
| with a barcode in the shipped files                                        | 0 (measured 2026-12-20)    |
| with a registration number                                                | 0                          |
| with active-ingredient text                                               | 24,689 (89.4%)             |
| every ingredient mapped                                                   | 17,263 (62.5%)             |
| some ingredients mapped                                                   | 4,794 (17.4%)              |
| any ingredient mapped                                                     | 22,057 (79.9%)             |
| no ingredient could be mapped                                             | 2,632 (9.5%)               |
| no ingredient text at all                                                 | 2,928 (10.6%)              |
| ingredient tokens mapped                                                  | 50,912 / 62,981 (80.8%)    |
| distinct ingredients                                                      | 2,168                      |

**The barcode row used to read 10,900 (39.5%), and no file in this repository can produce that
number.** Measured on 2026-12-20: `catalog/import/egyptian-catalogue-seed.csv` has seven
columns and none of them is a barcode (`head -1` on the file, 27,617 data rows), and
`catalog/egyptian-medications.jsonl` rows carry four keys - `medication_id`,
`trade_name_en`, `ingredient_ids`, `ingredient_mapping` - with no barcode among them. Seeding
the CSV and counting the column agrees: `SELECT count(*) FROM medications WHERE gtin IS NOT
NULL` returns 0, and `medication_barcodes` is empty. The 10,900 was measured against an
earlier source that had the field; the artefacts that ship here do not, so the figure is
recorded as history rather than as coverage. A reader who needs barcodes should not expect
them from these files.
| products with two or more ingredients (usable for interaction pairs)      | 9,147                      |
| mappings reviewed by a human                                              | 0                          |

Confidence tiers across the 22,057 mapped products: 20,967 have every ingredient at
≥ 0.90, 1,051 sit at 0.85, and 39 fall below 0.85.

## How the mapping works

Ingredient text is split on `+ / & , ;`, normalised (lowercase, strengths stripped,
parentheticals dropped), then matched down a ladder, first match wins:

| method                            | confidence  | meaning                                                                                                                                            |
| --------------------------------- | ----------- | -------------------------------------------------------------------------------------------------------------------------------------------------- |
| `exact`                           | 0.95        | token equals an RxNorm ingredient name                                                                                                             |
| `synonym`                         | 0.90        | INN/Egyptian spelling bridged to the RxNorm name (paracetamol → acetaminophen, salbutamol → albuterol, b12 → vitamin B12, d3 → cholecalciferol)    |
| `normalized_form`                 | 0.90        | salt/pack words stripped (bisoprolol fumarate → bisoprolol)                                                                                        |
| `rxnav_exact` / `rxnav_contained` | 0.90 / 0.85 | confirmed through the RxNav API after the local vocabulary missed it                                                                               |
| `rxnav_exact_via_pin`             | 0.85        | resolved from a salt (PIN) concept to its parent ingredient                                                                                        |
| `contained`                       | 0.85        | the token is a whole-word part of exactly one ingredient name                                                                                      |
| `fuzzy`                           | 0.75        | spelling repair only; rejected when digits or the head noun differ, so "vitamin b1" cannot land on B12 and "snake oil" cannot land on an antivenin |

The hand-written synonym table (`tools/catalog-egypt/identity.py`) is the weakest
link and the one place a pharmacist's read is worth the time.

## Licence: what the source offers, and what is not established

eg-drugs is **offered as CC BY 4.0 by its uploader**, and that offer is what every
row's provenance records (`license`) alongside its status (`license_status`:
`clearance_pending`). Whether the uploader held title to grant it is **not
established**: the rows match a commercial Egyptian catalogue that reserves all
rights, and the licence was asserted the same day the repository removed its crawl
columns. Clearance to distribute this data inside a paid product is therefore
**pending** one of three routes: a written licence from the data holder, an EDA
permission for the Generics field, or a rebuild from primary documents with a
per-row source. `docs/egyptian-catalogue-sources.md` section 4 carries the evidence.

The attribution still ships, because it is the condition of the offer being relied
on and it costs nothing: PharmaOS shows "Egyptian Drug Database (eg-drugs) by
Mahmoud Mohamed", linked to https://github.com/mahmoudfalous/eg-drugs, on the About
page (`apps/web/src/app/(app)/about/page.tsx`, "Data sources and licences"),
together with the NLM acknowledgement NLM asks for on RxNorm-derived data. That
surface is a condition being met, not evidence that clearance was obtained.

## What the Arabic names do and do not change

The catalogue carries `trade_name_ar` on 27,612 of 27,617 rows (`with_arabic_name`
in `coverage.json`). Before that field was carried, an Arabic query could not reach
this file at all, so the reachable share of a pharmacist's Arabic list was zero.
Measured on 16 December 2026 against the user's own 33,374-row inventory workbook:
14,628 of 27,658 medicine-looking Arabic names (52.9%) now reach a product, and
7,802 (28.2%) resolve end to end with a matching strength, pack and ingredient id.

The end-to-end rate did not rise with the Arabic field, and reading that as a failed
change is the mistake this section exists to prevent. The cap is the composition
text, not the name: only 9,961 of the workbook's 33,374 rows carry any
`scientific_name` (29.8%), and 13,030 of its medicine-looking names are brands this
catalogue does not contain at all (47.1%). The Arabic field was the door; the
ingredient text and the source's coverage are the room.

## Known limits

- **No registration numbers.** No free Egyptian source carries them; only the EDA
  portal does and it sits behind a CAPTCHA.
- **Prices are a re-publisher's snapshot** (source repo last committed 2026-11-02),
  not EDA's official price list. They cross-check 93.4% against a second independent
  dataset, which shows internal consistency, not official accuracy.
- **The seed path carries no barcode column, and neither does the seed file.** `seed_service`
  creates medication + box packaging + price history only, so no barcode reaches the database
  through `catalog-seed` at all - there is nothing in the file to carry one. Barcodes need a
  barcode-bearing import (the workbook path, which has GS1 validation and a placeholder rule)
  or scanning at receiving.
- **No route.** The source has no route column, so `route` ships empty and the
  pipeline records it as absent rather than guessing.
- **Herbals and cosmetics have no RxNorm concept** (aloe vera, chamomile, jojoba,
  honey, keratin). They are counted as unmapped rather than forced onto a near
  neighbour. They also take no part in drug interactions.
- **RxNorm is US naming.** The synonym bridge is what closes that gap.
