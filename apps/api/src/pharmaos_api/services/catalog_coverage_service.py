"""Coverage: what each product has, what it lacks, and how much of the catalog can
be sold today.

The catalog says "24,949 products". That number is true and useless on its own: a
product with no Arabic name cannot be found at the counter, one with no barcode
cannot be scanned, and one with no price cannot be sold at all. This module answers
those questions per product and then once for the whole catalog, from one view
(catalog_item_coverage) so a screen and a report cannot disagree.

The five things a pharmacist is told about, each either present or missing:

  identity    the definition: both names, scientific name, manufacturer (the
              licence holder), classification, dosage form, strength, country
  ingredient  an active ingredient is recorded
  barcode     a REAL barcode: the till's own scan table, or a GTIN on a pack. The
              import stores a placeholder as absence, so a placeholder never counts
  price       a sellable pack carries a price the till would charge
  packaging   there is a sellable pack at all

`saleable` is the one number that combines them, and it is deliberately narrow: a
sellable pack with a positive price is exactly what the POS needs. An item that is
missing its Arabic name is still saleable, and telling the pharmacist otherwise
would push him to fix the wrong thing first.

Missing gaps are stable CODES ('identity.trade_name_ar', 'barcode', ...), never
sentences: the API layer carries no Arabic or English prose (CLAUDE.md), and the
screen translates them. That also makes the gaps countable, which is what the
catalog-level summary is.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode

#: The axes a screen shows, in the order it shows them.
AXES: tuple[str, ...] = ("identity", "ingredient", "barcode", "price", "packaging")

#: Every gap code the view can report, grouped by the axis it belongs to. Kept here
#: (and asserted against the view in the tests) so a screen can label the axis of a
#: code it does not recognise instead of printing the raw identifier.
GAP_CODES: dict[str, tuple[str, ...]] = {
    "identity": (
        "identity.trade_name_en",
        "identity.trade_name_ar",
        "identity.scientific_name",
        "identity.manufacturer",
        "identity.classification",
        "identity.dosage_form",
        "identity.strength",
        "identity.country_code",
    ),
    "ingredient": ("ingredient",),
    "barcode": ("barcode",),
    "price": ("price",),
    "packaging": ("packaging",),
}

_ITEM_COLUMNS = (
    "medication_id, trade_name, trade_name_ar, sellable_levels, identity_present, "
    "ingredient_present, barcode_present, price_present, packaging_present, saleable, missing"
)
_ITEM_FIELDS = tuple(column.strip() for column in _ITEM_COLUMNS.split(","))


def _pct(part: int, whole: int) -> float:
    if whole <= 0:
        return 0.0
    return round(100.0 * part / whole, 1)


def _item_out(row: Any) -> dict[str, Any]:
    item: dict[str, Any] = {field: getattr(row, field, None) for field in _ITEM_FIELDS}
    item["medication_id"] = str(item["medication_id"])
    missing = list(item.get("missing") or [])
    item["missing"] = missing
    item["missing_axes"] = sorted({code.split(".", 1)[0] for code in missing})
    return item


async def summary(session: AsyncSession) -> dict[str, Any]:
    """The catalog in one screen: how many products, how many sellable, what is missing."""
    totals = (
        await session.execute(
            text(
                "SELECT count(*),"
                " count(*) FILTER (WHERE saleable),"
                " count(*) FILTER (WHERE NOT saleable),"
                " count(*) FILTER (WHERE identity_present),"
                " count(*) FILTER (WHERE ingredient_present),"
                " count(*) FILTER (WHERE barcode_present),"
                " count(*) FILTER (WHERE price_present),"
                " count(*) FILTER (WHERE packaging_present)"
                " FROM catalog_item_coverage"
            )
        )
    ).one()
    products = int(totals[0])
    saleable = int(totals[1])
    present = {
        "identity": int(totals[3]),
        "ingredient": int(totals[4]),
        "barcode": int(totals[5]),
        "price": int(totals[6]),
        "packaging": int(totals[7]),
    }
    gaps = [
        {
            "code": str(code),
            "axis": str(code).split(".", 1)[0],
            "products": int(count),
            "pct": _pct(int(count), products),
        }
        for code, count in (
            await session.execute(
                text(
                    "SELECT code, count(*) FROM catalog_item_coverage,"
                    " unnest(missing) AS code GROUP BY code ORDER BY 2 DESC, 1"
                )
            )
        ).all()
    ]
    recorded = int((await session.execute(text(_RECORDED_COUNT_SQL))).scalar_one())
    return {
        "products": products,
        "recorded": recorded,
        "unrecorded": products - recorded,
        "saleable": saleable,
        "not_saleable": products - saleable,
        "saleable_pct": _pct(saleable, products),
        "axes": {
            axis: {
                "present": present[axis],
                "missing": products - present[axis],
                "present_pct": _pct(present[axis], products),
            }
            for axis in AXES
        },
        "gaps": gaps,
    }


async def items(
    session: AsyncSession,
    *,
    missing: str | None = None,
    saleable: bool | None = None,
    recorded: bool | None = None,
    search: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Products, worst first: the ones that cannot be sold lead, then by name.

    `missing` narrows to one gap code (the "show me everything with no barcode"
    question), `saleable` to one side of the headline number.
    """
    where = ["TRUE"]
    params: dict[str, Any] = {"limit": limit, "offset": offset}
    if missing:
        known = {code for codes in GAP_CODES.values() for code in codes}
        if missing not in known:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message="Unknown gap code.",
                details={"code": missing, "known_codes": sorted(known)},
            )
        where.append(":missing = ANY(missing)")
        params["missing"] = missing
    if saleable is not None:
        where.append("saleable = :saleable")
        params["saleable"] = saleable
    if recorded is not None:
        # "show me what nobody has sourced yet" - the question the trust screen
        # exists to answer, and the one a count alone cannot.
        where.append(_RECORDED_SQL if recorded else f"NOT {_RECORDED_SQL}")
    if search:
        where.append("(trade_name ILIKE :search OR trade_name_ar ILIKE :search)")
        params["search"] = f"%{search}%"
    clause = " AND ".join(where)

    rows = (
        await session.execute(
            text(
                f"SELECT {_ITEM_COLUMNS} FROM catalog_item_coverage c"  # noqa: S608 - literal
                f" WHERE {clause}"
                " ORDER BY saleable, array_length(missing, 1) DESC NULLS LAST, trade_name, "
                "medication_id"
                " LIMIT :limit OFFSET :offset"
            ).bindparams(**params)
        )
    ).all()
    total = (
        await session.execute(
            text(
                "SELECT count(*) FROM catalog_item_coverage c"  # noqa: S608 - literal clause
                f" WHERE {clause}"
            ).bindparams(
                **{key: value for key, value in params.items() if key not in {"limit", "offset"}}
            )
        )
    ).scalar_one()
    return {"items": [_item_out(row) for row in rows], "total": int(total)}


#: What the system can say about one field's value. Four of these come from
#: catalog_field_provenance; the fifth is what is left when nothing recorded one.
#:
#: There is deliberately no score here. A number like "0.8" would have to be
#: computed from something, and every candidate (how many sources agree? how
#: trusted is the source?) is a formula nobody at the counter can check. The
#: vocabulary plus its evidence answers the only question that matters: where did
#: this come from, when, and is it confirmed.
UNKNOWN_STATE = "unknown"
_PROVENANCE_SQL = text("""
    SELECT p.entity_kind, p.field, p.value_state, p.source_kind,
           p.source_ref, p.source_url, p.approved_at
      FROM catalog_field_provenance p
     WHERE p.superseded_at IS NULL
       AND (
            (p.entity_kind = 'product_identity' AND p.entity_id IN (
                SELECT id FROM catalog_product_identities WHERE medication_id = :m))
         OR (p.entity_kind = 'active_ingredient' AND p.entity_id IN (
                SELECT a.id FROM catalog_active_ingredients a
                  JOIN catalog_product_identities pi ON pi.id = a.identity_id
                 WHERE pi.medication_id = :m))
         OR (p.entity_kind = 'pack_identity' AND p.entity_id IN (
                SELECT id FROM catalog_pack_identities WHERE medication_id = :m))
         OR (p.entity_kind = 'price' AND p.entity_id IN (
                SELECT v.id FROM catalog_price_versions v
                  JOIN catalog_pack_identities pk ON pk.id = v.packaging_id
                 WHERE pk.medication_id = :m))
       )
     ORDER BY p.entity_kind, p.field
""")


#: Does this product have ANY recorded provenance? The four record kinds a product's
#: values can live on, resolved from the product itself.
#:
#: Written as ONE set, not as four correlated EXISTS arms. The EXISTS form made
#: PostgreSQL scan the identity tables for every (product, provenance) pair: 41.8
#: seconds on a 40,802-product catalogue with 1,307 provenance rows, on the number at
#: the top of the trust screen. As a set it is built once and probed per row - 21.6 ms
#: on a 33,408-product catalogue. Keep it a set: tests/test_catalog_coverage_plans.py
#: fails if the plan grows a per-row subplan again.
#:
#: SECOND COPY: _RECORDED_COUNT_SQL below says the same four arms in full. If you
#: change which record kinds count as provenance, change BOTH - the list filter reads
#: this fragment, the summary count reads that statement.
_RECORDED_SQL = """
    c.medication_id IN (
        SELECT pi.medication_id
          FROM catalog_field_provenance p
          JOIN catalog_product_identities pi ON pi.id = p.entity_id
         WHERE p.superseded_at IS NULL AND p.entity_kind = 'product_identity'
        UNION
        SELECT pi.medication_id
          FROM catalog_field_provenance p
          JOIN catalog_active_ingredients a ON a.id = p.entity_id
          JOIN catalog_product_identities pi ON pi.id = a.identity_id
         WHERE p.superseded_at IS NULL AND p.entity_kind = 'active_ingredient'
        UNION
        SELECT pk.medication_id
          FROM catalog_field_provenance p
          JOIN catalog_pack_identities pk ON pk.id = p.entity_id
         WHERE p.superseded_at IS NULL AND p.entity_kind = 'pack_identity'
        UNION
        SELECT pk.medication_id
          FROM catalog_field_provenance p
          JOIN catalog_price_versions v ON v.id = p.entity_id
          JOIN catalog_pack_identities pk ON pk.id = v.packaging_id
         WHERE p.superseded_at IS NULL AND p.entity_kind = 'price'
    )
"""


#: Which coverage gap code a provenance field feeds. The coverage view decides whether
#: a VALUE is there; provenance explains where it came from, and the screen needs the
#: two to line up. The mapping lives here, next to the codes it names, because a screen
#: keeping its own copy is a second definition that drifts the first time a field is
#: added. `None` means the field feeds no gap code and the screen shows it as recorded.
_MISSING_CODE_FOR_FIELD: dict[str, str] = {
    "trade_name_en": "identity.trade_name_en",
    "trade_name_ar": "identity.trade_name_ar",
    "scientific_name": "identity.scientific_name",
    "manufacturer": "identity.manufacturer",
    "classification": "identity.classification",
    "dosage_form": "identity.dosage_form",
    "strength": "identity.strength",
    "country_code": "identity.country_code",
    "gtin": "barcode",
    "price": "price",
    "ingredient_name": "ingredient",
    "pack_size": "packaging",
    "pack_unit": "packaging",
}


#: How many products have ANY recorded provenance. Written out in full rather than
#: composed from the fragment above: a statement assembled at import time is the same
#: shape a request value gets interpolated into later.
#:
#: SECOND COPY: the EXISTS body below is _RECORDED_SQL written out again. If
#: you change which record kinds count as provenance, change BOTH - the list filter
#: reads the fragment, the summary count reads this statement.
_RECORDED_COUNT_SQL = """
    SELECT count(*) FROM (
        SELECT pi.medication_id AS medication_id
          FROM catalog_field_provenance p
          JOIN catalog_product_identities pi ON pi.id = p.entity_id
         WHERE p.superseded_at IS NULL AND p.entity_kind = 'product_identity'
        UNION
        SELECT pi.medication_id
          FROM catalog_field_provenance p
          JOIN catalog_active_ingredients a ON a.id = p.entity_id
          JOIN catalog_product_identities pi ON pi.id = a.identity_id
         WHERE p.superseded_at IS NULL AND p.entity_kind = 'active_ingredient'
        UNION
        SELECT pk.medication_id
          FROM catalog_field_provenance p
          JOIN catalog_pack_identities pk ON pk.id = p.entity_id
         WHERE p.superseded_at IS NULL AND p.entity_kind = 'pack_identity'
        UNION
        SELECT pk.medication_id
          FROM catalog_field_provenance p
          JOIN catalog_price_versions v ON v.id = p.entity_id
          JOIN catalog_pack_identities pk ON pk.id = v.packaging_id
         WHERE p.superseded_at IS NULL AND p.entity_kind = 'price'
    ) recorded
    JOIN medications m ON m.id = recorded.medication_id AND NOT m.is_deleted
"""


async def provenance_for(session: AsyncSession, medication_id: uuid.UUID) -> dict[str, Any]:
    """The current provenance of every recorded field of one product.

    Keyed `entity_kind.field`, because the same field name exists on more than one
    record (a trade name on the product identity is not the pack's). A field with no
    row is simply absent: `UNKNOWN_STATE` is what the screen shows for anything it
    did not receive, and the API never invents a value to fill the gap.
    """
    rows = (await session.execute(_PROVENANCE_SQL.bindparams(m=medication_id))).all()
    out: dict[str, Any] = {}
    for entity_kind, field, value_state, source_kind, source_ref, source_url, approved_at in rows:
        out[f"{entity_kind}.{field}"] = {
            "state": str(value_state),
            "source_kind": str(source_kind),
            "source_ref": source_ref,
            "source_url": source_url,
            "recorded_at": approved_at.isoformat() if approved_at is not None else None,
            # The coverage code this field feeds, so the screen can line a recorded
            # value up with the gap list without keeping its own table of fields.
            "missing_code": _MISSING_CODE_FOR_FIELD.get(field),
        }
    return out


#: The value behind each field the coverage view reports present, and the record it was read
#: from. A count that says a field is there has to be checkable against the thing the catalogue
#: screen prints; without the value the screen can only say "present", which is what let the
#: counts disagree with the list for a whole round.
#:
#: `medications` is the product record the catalogue draws. `medication_packaging` holds the
#: price the till charges. Nothing is inferred: a field with no value here has none, and the
#: screen says so instead of printing a guess.
_VALUE_SQL = text("""
    SELECT m.trade_name, m.trade_name_ar, m.scientific_name, m.manufacturer,
           m.drug_class, m.dosage_form, m.strength, m.gtin,
           (SELECT p.selling_price
              FROM medication_packaging p
             WHERE p.medication_id = m.id AND NOT p.is_deleted AND p.is_sellable
             ORDER BY p.selling_price DESC NULLS LAST
             LIMIT 1) AS selling_price,
           -- A PACK IS A FACT THE VIEW COUNTS AS PRESENT, so the panel needs the pack's own words:
           -- without them it printed «غير معروف» over a product the chip said had one.
           -- The pack's own words: its level and its unit name, which is what the product record
           -- holds. A pack column that does not exist would have made this endpoint 500 on every
           -- product - the query is run against the database before it is trusted, not after.
           (SELECT NULLIF(btrim(p.name_ar), '')
              FROM medication_packaging p
             WHERE p.medication_id = m.id AND NOT p.is_deleted AND p.is_sellable
             ORDER BY p.is_default_sale DESC, p.level
             LIMIT 1) AS pack_text,
           -- The barcode the till would scan, when the product record carries one.
           (SELECT b.barcode
              FROM medication_barcodes b
             WHERE b.medication_id = m.id AND NOT b.is_deleted
             ORDER BY b.created_at DESC NULLS LAST, b.id DESC
             LIMIT 1) AS barcode_value
      FROM medications m
     WHERE m.id = :m AND NOT m.is_deleted
""")

#: Field code -> the column that holds the value the catalogue prints for it. Kept next to
#: `_MISSING_CODE_FOR_FIELD` on purpose: a field that gains a gap code and no value mapping
#: would put the screen back where it was.
_VALUE_SOURCE: dict[str, str] = {
    "identity.trade_name_en": "trade_name",
    "identity.trade_name_ar": "trade_name_ar",
    "identity.scientific_name": "scientific_name",
    "identity.manufacturer": "manufacturer",
    "identity.classification": "drug_class",
    "identity.dosage_form": "dosage_form",
    "identity.strength": "strength",
    "barcode": "barcode_value",
    "price": "selling_price",
    "packaging": "pack_text",
    # The catalogue prints the scientific name under «المادة الفعالة», so that is the value
    # this field is about when no structured ingredient row exists.
    "ingredient": "scientific_name",
}


async def values_for(session: AsyncSession, medication_id: uuid.UUID) -> list[dict[str, Any]]:
    """Every field value this product holds, with the record it came from.

    Only fields with a value are returned: absence is the coverage view's `missing` list, and a
    caller that receives nothing for a code is being told there is nothing, not that nobody
    asked.
    """
    row = (await session.execute(_VALUE_SQL.bindparams(m=medication_id))).mappings().first()
    if row is None:
        return []
    out: list[dict[str, Any]] = []
    for code, column in _VALUE_SOURCE.items():
        raw = row.get(column)
        if raw is None:
            continue
        value = str(raw).strip()
        if not value:
            continue
        out.append({"code": code, "value": value, "source": "product_record"})
    return out


async def item(session: AsyncSession, *, medication_id: uuid.UUID) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                f"SELECT {_ITEM_COLUMNS} FROM catalog_item_coverage"  # noqa: S608 - literal columns
                " WHERE medication_id = :medication_id"
            ).bindparams(medication_id=medication_id)
        )
    ).first()
    if row is None:
        raise ApiError(ErrorCode.NOT_FOUND, 404, message="No coverage row for this product.")
    payload = _item_out(row)
    # Where each recorded value came from, and "unknown" for the fields nobody
    # recorded: the screen shows certainty as evidence, never as a score.
    payload["provenance"] = await provenance_for(session, medication_id)
    payload["values"] = await values_for(session, medication_id)
    return payload
