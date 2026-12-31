# The catalogue's provenance, and the two review files removed from the public tree

This file records what was removed from `catalog/review/` on 31 December 2026, why, and what it was - so
that the removal is a decision a reader can check rather than a gap nobody explains.

## What was removed

| file | rows | sha256 (at the commit before removal) |
| --- | --- | --- |
| `catalog/review/ingredient-fills-from-workbook.jsonl` | 139 | `01b3c36536fc0c1e88e6c4c0b46d6a0d144f7607dfab9d0003221ba78c7e67da` |
| `catalog/review/product-name-aliases.jsonl` | 46 | `cbb97c8014a6f0c7f73200f310bdec51db0df965341b25a7f6afebaed40ba070` |

Both are JSON-lines records derived from the owner's own pharmacy inventory workbook. The first carries
`medication_id`, the English and Arabic trade names, and the workbook's own `workbook_internal_code` and
`workbook_scientific_name` per row, with the ingredient ids each was matched to. The second carries a
canonical Arabic product name and the Arabic aliases seen in that workbook.

## Why they were removed

They derive from the owner's inventory workbook - his commercial data - and they were published in a
public repository with nothing marking them private. **Nothing in the tree reads them**: a search of the
whole repository for either filename returns no reference at all, no gate ratchets them, and the
installer does not carry `catalog/` (its `datas` are `tzdata`, `supabase/migrations` and
`packages/db/seeds`). So removing them costs nothing functionally and removes an exposure that had no
purpose.

The owner was asked twice: first he said to leave them, then delegated the decision - «اعمل الافضل» - and
the decision taken on his behalf was removal.

## Where the record survives

A copy of both files is kept outside the repository, in the writer's evidence directory at
`/workspace/evidence/catalogue-review-removed/`, with the same names and the same sha256 values as above.
The trail exists; the public tree does not carry it.

## What this does not change

The catalogue seed itself (`catalog/import/egyptian-catalogue-seed.csv`) stays, with its four ratchet pins
in `scripts/guards/ratchet.json` untouched. The installer does not bundle the catalogue, so "do not ship an
unlicensed seed" is true of the installer and, before this change, false of the repository - that sentence
is how the state should be described until DATA-01's provenance record is complete.
