"""التصدير: الصيغة المفتوحة التي يسمّيها التصميم §9.

JSON Lines + JSON Schema (draft 2020-12) + manifest.json + SHA256SUMS.
القاعدة: أي بيانات يستطيع التطبيق عرضها يجب أن يستطيع تصديرها بصيغة تُقرأ
بلا التطبيق. سطر واحد لكل سجل، UTF-8، عربي بلا تحويل.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "https://json-schema.org/draft/2020-12/schema"

PRODUCT_SCHEMA = {
    "$schema": SCHEMA_VERSION,
    "$id": "https://pharmaos.example/schemas/ref.product.json",
    "title": "ref.product",
    "type": "object",
    "required": ["product_ref", "source_id", "dataset_version", "review_status"],
    "properties": {
        "product_ref": {"type": "string"},
        "trade_name_ar": {"type": ["string", "null"]},
        "trade_name_en": {"type": ["string", "null"]},
        "gtin": {"type": ["string", "null"], "pattern": "^[0-9]{14}$"},
        "eda_registration_no": {"type": ["string", "null"]},
        "dosage_form": {"type": ["string", "null"]},
        "strength_text": {"type": ["string", "null"]},
        "pack_description": {"type": ["string", "null"]},
        "manufacturer": {"type": ["string", "null"]},
        "source_id": {"type": "string"},
        "dataset_version": {"type": "string"},
        "review_status": {"enum": ["reviewed", "proposed", "rejected"]},
        "identity_method": {"type": ["string", "null"]},
    },
}

INGREDIENT_SCHEMA = {
    "$schema": SCHEMA_VERSION,
    "$id": "https://pharmaos.example/schemas/ref.ingredient.json",
    "title": "ref.ingredient",
    "type": "object",
    "required": [
        "ingredient_id",
        "preferred_name",
        "namespace",
        "source_id",
        "dataset_version",
        "review_status",
    ],
    "properties": {
        "ingredient_id": {"type": "string"},
        "preferred_name": {"type": "string"},
        "name_ar": {"type": ["string", "null"]},
        "namespace": {"type": "string"},
        "namespace_id": {"type": ["string", "null"]},
        "identity_status": {"type": "string"},
        "source_id": {"type": "string"},
        "dataset_version": {"type": "string"},
        "review_status": {"enum": ["reviewed", "proposed", "rejected"]},
    },
}


def _jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True, default=str))
            fh.write("\n")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def export_dataset(
    out_dir: str,
    *,
    dataset_id: str,
    version: str,
    products: list[dict[str, Any]],
    ingredients: list[dict[str, Any]],
    links: list[dict[str, Any]],
    sources: list[dict[str, Any]],
    extra_files: dict[str, str] | None = None,
) -> dict[str, Any]:
    """يبني مجلد إصدار كاملًا ويُرجع الـmanifest.

    البنية مطابقة لما يصفه التصميم §6.1: ملفات + manifest + SHA256SUMS.
    """
    root = Path(out_dir)
    root.mkdir(parents=True, exist_ok=True)

    files: dict[str, Path] = {}
    files["products.jsonl"] = root / "products.jsonl"
    _jsonl(files["products.jsonl"], products)

    files["ingredients.jsonl"] = root / "ingredients.jsonl"
    _jsonl(files["ingredients.jsonl"], ingredients)

    files["product_ingredient.jsonl"] = root / "product_ingredient.jsonl"
    _jsonl(files["product_ingredient.jsonl"], links)

    files["sources.json"] = root / "sources.json"
    files["sources.json"].write_text(
        json.dumps(sources, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    files["schema.product.json"] = root / "schema.product.json"
    files["schema.product.json"].write_text(
        json.dumps(PRODUCT_SCHEMA, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    files["schema.ingredient.json"] = root / "schema.ingredient.json"
    files["schema.ingredient.json"].write_text(
        json.dumps(INGREDIENT_SCHEMA, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    for name, content in (extra_files or {}).items():
        path = root / name
        path.write_text(content, encoding="utf-8")
        files[name] = path

    checksums = {name: _sha256(path) for name, path in sorted(files.items())}
    manifest = {
        "dataset_id": dataset_id,
        "version": version,
        "release_status": "DRAFT",
        "review_basis": "machine_extracted",
        "counts": {
            "products": len(products),
            "ingredients": len(ingredients),
            "product_ingredient": len(links),
            "sources": len(sources),
        },
        "files": checksums,
    }
    (root / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [f"{digest}  {name}" for name, digest in checksums.items()]
    (root / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return manifest
