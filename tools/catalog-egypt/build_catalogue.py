"""Build the Egyptian catalogue, the RxNorm ingredient spine, and the import workbook.

Inputs
  --source-csv      Egyptian product rows (eg-drugs data/eg_drugs.csv, offered as CC BY 4.0)
  --rx-in           RxNorm ingredient concepts (allconcepts.json?tty=IN from RxNav)
  --token-matches   output of identity.py (offline matches)
  --remote-cache    output of resolve_ingredients.py (RxNav-confirmed matches)

Outputs
  <out>/egyptian-medications.jsonl   runtime map the DDI service reads
  <out>/global-ingredients.jsonl     the ingredient spine it references
  <out>/coverage.json                measured coverage
  <out>/import/egyptian-catalogue.xlsx   Inventory_Import workbook for catalog_pipeline

Nothing here marks a mapping as reviewed: `reviewed` is always false, and every
record carries the confidence and the method that produced it.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import re
from collections import Counter

from identity import split_tokens

SOURCE_URL = "https://github.com/mahmoudfalous/eg-drugs"
#: What the dataset's uploader offers. This is not a finding that the offer is
#: valid: the uploader's title to license these rows is not established, and
#: clearance for a paid product is pending. See docs/egyptian-catalogue-sources.md,
#: section 4.
SOURCE_LICENSE = "CC BY 4.0 (offered by the dataset uploader)"
SOURCE_LICENSE_STATUS = "clearance_pending"
SOURCE_ATTRIBUTION = "Egyptian Drug Database (eg-drugs) by Mahmoud Mohamed"

#: Written into coverage.json so a later reader cannot read "28.2 percent" as a
#: failed change. Measured 16 Dec 2026 against the user's 33,374-row inventory
#: workbook: carrying the Arabic name is what lets an Arabic query reach this
#: file at all, but the end-to-end rate is capped by the ingredient text and by
#: products the source does not contain, not by the Arabic name.
SIMILARITY_RULE_NOTE = (
    "From patch 0011 the resolver may not resolve a token by similarity. Any build "
    "made after 0011 must therefore report fewer matches than the coverage.json "
    "committed before it, which counted 350 token matches under the fuzzy method. "
    "The fall is the rule working, not a regression: every one of those 350 is now "
    "either refused with its candidate and distance, or written into "
    "catalog/review/synonym-proposals.jsonl for a person to accept. Compare a "
    "post-0011 number against a post-0011 build, never against the file that "
    "predates the rule."
)

ARABIC_REACH_NOTE = (
    "trade_name_ar is carried so an Arabic query can reach this file at all. "
    "It does not raise the end-to-end resolution rate: that is capped by the "
    "ingredient text (see with_active_ingredient_text and no_ingredient_text) and "
    "by products absent from the source. Measured 16 Dec 2026 against the user's "
    "33,374-row inventory workbook: 52.9 percent of 27,658 medicine-looking Arabic "
    "names reach a product, 28.2 percent resolve end to end, and only 29.8 percent "
    "of the workbook's own rows carry any composition text."
)

#: The 18 columns the catalog_pipeline workbook contract expects (types.py
#: SOURCE_COLUMNS). Stock columns are emitted empty: a reference catalogue is not
#: a stock count, and the pipeline deliberately ignores them.
WORKBOOK_COLUMNS = (
    "internal_code",
    "trade_name_en",
    "trade_name_ar",
    "scientific_name",
    "manufacturer",
    "drug_class",
    "route",
    "gtin",
    "price_egp",
    "branch",
    "batch_number",
    "expiry_date",
    "quantity",
    "purchase_price",
    "reorder_point",
    "min_stock_level",
    "max_stock_level",
    "shelf_location",
)


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def load_matches(token_matches: str, remote_cache: str) -> dict[str, dict]:
    with open(token_matches, encoding="utf-8") as handle:
        merged = json.load(handle)
    if os.path.exists(remote_cache):
        with open(remote_cache, encoding="utf-8") as handle:
            cached = json.load(handle)
        for key, value in cached.items():
            if value and key not in merged:
                merged[key] = value
    return merged


def build(
    source_csv: str,
    matches: dict[str, dict],
    captured_at: str,
    reasons: dict[str, str] | None = None,
):
    with open(source_csv, encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    ingredients: dict[str, dict] = {}
    products: list[dict] = []
    stats: Counter[str] = Counter()

    for index, row in enumerate(rows, start=1):
        active = clean(row["active"])
        tokens = split_tokens(active) if active else []
        mapped: list[tuple[str, str, dict]] = []
        unmapped: list[str] = []
        confidences: list[float] = []
        for token in tokens:
            match = matches.get(token)
            # A token may resolve to several ingredients when the source text is a
            # combination line that carries no separators ("vitamin a vitamin c
            # vitamin d3"). component resolution emits a list for those; a single
            # match is still a dict.
            for one in match if isinstance(match, list) else ([match] if match else []):
                ingredient_id = f"ing_rxcui_{one['rxcui']}"
                mapped.append((ingredient_id, token, one))
                confidences.append(one["confidence"])
                ingredients.setdefault(
                    ingredient_id,
                    {
                        "ingredient_id": ingredient_id,
                        "rxcui": one["rxcui"],
                        "name": one["name"],
                        "source": "RxNorm (RxNav API, tty=IN)",
                        "source_url": "https://rxnav.nlm.nih.gov/",
                        "captured_at": captured_at,
                    },
                )
            if not match:
                unmapped.append(token)

        if not tokens:
            status, confidence = "no_ingredient_data", 0.0
        elif not unmapped:
            status, confidence = "auto_matched", round(sum(confidences) / len(confidences), 3)
        elif mapped:
            status, confidence = "auto_partial", round(sum(confidences) / len(confidences), 3)
        elif unmapped and all(
            (reasons or {}).get(token) == "not_a_drug_ingredient" for token in unmapped
        ):
            # Every token names a category, not a substance ("sun protection
            # formula", "multivitamins", "milk formula stage 1"). The row states no
            # active ingredient, which is a fact about the product, not a failed
            # match, and it must not be counted as one.
            status, confidence = "no_ingredient_stated", 0.0
        else:
            status, confidence = "unmapped", 0.0
        stats[status] += 1

        raw_id = row["id"].strip()
        product_id = f"egmed_{int(raw_id):06d}" if raw_id.isdigit() else f"egmed_{index:06d}"
        products.append(
            {
                "medication_id": product_id,
                "trade_name_en": clean(row["name"]),
                "trade_name_ar": clean(row["arabic"]),
                "scientific_name": active,
                "ingredient_ids": [item[0] for item in mapped],
                "ingredient_names": [item[2]["name"] for item in mapped],
                "unmapped_ingredient_tokens": unmapped,
                "unmapped_reasons": [
                    {"token": token, "reason": (reasons or {}).get(token, "no_match")}
                    for token in unmapped
                ],
                "ingredient_mapping": {
                    "confidence": confidence,
                    "status": status,
                    "reviewed": False,
                    "method": sorted({item[2]["method"] for item in mapped}),
                },
                "manufacturer": clean(row["company"]),
                "drug_class": clean(row["description"]),
                "price_egp": float(row["price"]) if row["price"].strip() else None,
                "price_previous_egp": (float(row["oldprice"]) if row["oldprice"].strip() else None),
                "price_captured_at": captured_at,
                "barcode": clean(row["barcode"]) or None,
                "barcode_valid": row["barcode_valid"] == "1",
                "registration_number": None,
                "pack_units": clean(row["units"]),
                "provenance": {
                    "source_kind": "open_dataset",
                    "source_ref": "eg-drugs data/eg_drugs.csv",
                    "source_url": SOURCE_URL,
                    "source_row": index + 1,
                    "license": SOURCE_LICENSE,
                    "license_status": SOURCE_LICENSE_STATUS,
                    "attribution": SOURCE_ATTRIBUTION,
                    "captured_at": captured_at,
                },
            }
        )
    return rows, products, ingredients, stats


def coverage(products: list[dict], ingredients: dict, stats: Counter, source_rows: int) -> dict:
    total = len(products)

    def pct(value: int) -> float:
        return round(100.0 * value / total, 1) if total else 0.0

    with_arabic = sum(1 for p in products if (p.get("trade_name_ar") or "").strip())
    with_price = sum(1 for p in products if p["price_egp"] is not None)
    with_barcode = sum(1 for p in products if p["barcode"])
    with_valid = sum(1 for p in products if p["barcode"] and p["barcode_valid"])
    token_total = sum(len(split_tokens(p["scientific_name"])) for p in products)
    token_mapped = sum(len(p["ingredient_ids"]) for p in products)
    return {
        "source": {
            "name": "eg-drugs",
            "url": SOURCE_URL,
            "license": SOURCE_LICENSE,
            "license_status": SOURCE_LICENSE_STATUS,
            "products_in_source": source_rows,
        },
        "products": total,
        "with_price": with_price,
        "with_price_pct": pct(with_price),
        "with_barcode": with_barcode,
        "with_barcode_pct": pct(with_barcode),
        "with_valid_gtin_checksum": with_valid,
        "with_valid_gtin_pct": pct(with_valid),
        "with_registration_number": sum(1 for p in products if p["registration_number"]),
        "with_arabic_name": with_arabic,
        "with_arabic_name_pct": pct(with_arabic),
        "arabic_reach_note": ARABIC_REACH_NOTE,
        "similarity_rule_note": SIMILARITY_RULE_NOTE,
        "with_active_ingredient_text": sum(1 for p in products if p["scientific_name"]),
        "mapped_all_ingredients": stats["auto_matched"],
        "mapped_all_ingredients_pct": pct(stats["auto_matched"]),
        "mapped_some_ingredients": stats["auto_partial"],
        "mapped_some_ingredients_pct": pct(stats["auto_partial"]),
        "mapped_any_ingredient": stats["auto_matched"] + stats["auto_partial"],
        "mapped_any_ingredient_pct": pct(stats["auto_matched"] + stats["auto_partial"]),
        "unmapped_products": stats["unmapped"],
        "no_ingredient_stated": stats["no_ingredient_stated"],
        "without_stated_ingredient": sum(
            1 for p in products if not (p["scientific_name"] or "").strip()
        )
        + stats["no_ingredient_stated"],
        "unmapped_products_pct": pct(stats["unmapped"]),
        "no_ingredient_text": stats["no_ingredient_data"],
        "no_ingredient_text_pct": pct(stats["no_ingredient_data"]),
        "ingredient_tokens_total": token_total,
        "ingredient_tokens_mapped": token_mapped,
        "ingredient_tokens_mapped_pct": (
            round(100.0 * token_mapped / token_total, 1) if token_total else 0.0
        ),
        "distinct_ingredients": len(ingredients),
        "products_with_two_or_more_ingredients": sum(
            1 for p in products if len(p["ingredient_ids"]) >= 2
        ),
        "reviewed_mappings": 0,
        "mapping_methods": dict(
            Counter(method for p in products for method in p["ingredient_mapping"]["method"])
        ),
    }


def _xlsx_safe(value):
    """Strip control characters Excel refuses (some source rows carry 0x08)."""
    if isinstance(value, str):
        return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", value)
    return value


SEED_COLUMNS = (
    "commercial_name_en",
    "commercial_name_ar",
    "scientific_name",
    "manufacturer",
    "drug_class",
    "route",
    "price_egp",
)


def write_seed_csv(products: list[dict], path: str) -> None:
    """The CSV seed_service.seed_catalog() reads (pharmaos-api catalog-import)."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        # LF, not the csv module's default CRLF: a stray CR would end up in the
        # last column of every row on a reader that does not strip it.
        writer = csv.DictWriter(handle, fieldnames=SEED_COLUMNS, lineterminator="\n")
        writer.writeheader()
        for product in products:
            writer.writerow(
                {
                    "commercial_name_en": product["trade_name_en"],
                    "commercial_name_ar": product["trade_name_ar"],
                    "scientific_name": product["scientific_name"],
                    "manufacturer": product["manufacturer"],
                    "drug_class": product["drug_class"],
                    "route": "",
                    "price_egp": ("" if product["price_egp"] is None else product["price_egp"]),
                }
            )


def write_workbook(products: list[dict], path: str) -> None:
    """The Inventory_Import workbook catalog_pipeline's import_workbook() reads."""
    from openpyxl import Workbook

    os.makedirs(os.path.dirname(path), exist_ok=True)
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet("Inventory_Import")
    sheet.append(list(WORKBOOK_COLUMNS))
    for product in products:
        sheet.append(
            [
                _xlsx_safe(product["medication_id"]),
                _xlsx_safe(product["trade_name_en"]),
                _xlsx_safe(product["trade_name_ar"]),
                _xlsx_safe(product["scientific_name"]),
                _xlsx_safe(product["manufacturer"]),
                _xlsx_safe(product["drug_class"]),
                None,  # route: the source dataset has no route column
                product["barcode"],
                product["price_egp"],
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
            ]
        )
    workbook.save(path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-csv", required=True)
    parser.add_argument("--rx-in", required=True)
    parser.add_argument("--token-matches", required=True)
    parser.add_argument("--remote-cache", default="")
    parser.add_argument("--out", required=True)
    parser.add_argument("--workbook", default="")
    parser.add_argument(
        "--seed-csv",
        default="",
        help="write the 7-column CSV seed_service.seed_catalog() reads (catalog-import)",
    )
    parser.add_argument(
        "--full-jsonl",
        default="",
        help="optional dump of the full records (not shipped: the runtime file stays lean)",
    )
    parser.add_argument(
        "--token-reasons",
        default="",
        help="JSON map of unmapped token -> reason, so a gap is recorded instead of guessed",
    )
    parser.add_argument("--captured-at", default=dt.date.today().isoformat())
    args = parser.parse_args()

    matches = load_matches(args.token_matches, args.remote_cache)
    reasons: dict[str, str] = {}
    if args.token_reasons:
        with open(args.token_reasons, encoding="utf-8") as handle:
            reasons = json.load(handle)
    source_rows, products, ingredients, stats = build(
        args.source_csv, matches, args.captured_at, reasons
    )

    os.makedirs(args.out, exist_ok=True)
    # The runtime file carries what ddi_service reads (medication_id +
    # ingredient_ids) plus the mapping's confidence and status, and both trade
    # names. Arabic is carried because a pharmacist searches in Arabic: without
    # it an Arabic query cannot reach this file at all. Prices and barcodes stay
    # in the workbook.
    with open(
        os.path.join(args.out, "egyptian-medications.jsonl"), "w", encoding="utf-8"
    ) as handle:
        handle.writelines(
            json.dumps(
                {
                    "medication_id": product["medication_id"],
                    "trade_name_en": product["trade_name_en"],
                    "trade_name_ar": product["trade_name_ar"],
                    "ingredient_ids": product["ingredient_ids"],
                    "ingredient_mapping": {
                        "confidence": product["ingredient_mapping"]["confidence"],
                        "status": product["ingredient_mapping"]["status"],
                        "reviewed": False,
                    },
                },
                ensure_ascii=False,
            )
            + "\n"
            for product in products
        )
    if args.full_jsonl:
        with open(args.full_jsonl, "w", encoding="utf-8") as handle:
            handle.writelines(
                json.dumps(product, ensure_ascii=False) + "\n" for product in products
            )
    with open(os.path.join(args.out, "global-ingredients.jsonl"), "w", encoding="utf-8") as handle:
        handle.writelines(
            json.dumps(ingredients[key], ensure_ascii=False) + "\n"
            for key in sorted(ingredients, key=lambda item: ingredients[item]["name"].lower())
        )
    report = coverage(products, ingredients, stats, len(source_rows))
    with open(os.path.join(args.out, "coverage.json"), "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
        # prettier's format:check gate rejects a JSON file with no trailing
        # newline, so a regeneration must end the file with one.
        handle.write("\n")
    if args.seed_csv:
        write_seed_csv(products, args.seed_csv)
    if args.workbook:
        write_workbook(products, args.workbook)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
