"""Stage 7 — release: apply the approved facts to the live catalog, in one transaction.

Order inside a row, and why:

  1. resolve or create the medication (the POS anchor);
  2. write the product identity record and let it move the mirror;
  3. make sure the pack has a packaging level (a price needs one to belong to);
  4. write the packaging identity (size, unit, conversion) and the barcode;
  5. record the price as a commercial version — never as an UPDATE;
  6. remember the source's own key (internal_code) so the next pass matches.

Every applied fact keeps the state it was reviewed with, and every field it wrote
gets a `catalog_field_provenance` row with that state. That is the mechanism that
stops a PARTIAL third-party value from rendering as verified: the release copies
the review state, it does not invent one.

`before_state` on each fact is what a rollback restores. A row the batch CREATED
is marked as created, so a rollback can undo it without guessing.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.medication_names import CATALOG_NAME_LOCK_KEY, medication_name_key
from pharmaos_api.models import (
    CatalogBatch,
    CatalogBatchFact,
    CatalogExternalCode,
    CatalogPackIdentity,
    CatalogProductIdentity,
    Medication,
    MedicationBarcode,
    MedicationPackaging,
    MedicationUnitAllocation,
    User,
)
from pharmaos_api.services.pilot_import import is_placeholder_barcode
from pharmaos_api.services import (
    audit_service,
    catalog_identity_service,
    catalog_price_service,
    catalog_provenance_service,
    packaging_levels,
)
from pharmaos_api.services.catalog_identity_service import PackIdentityIn
from pharmaos_api.services.catalog_pipeline import support
from pharmaos_api.services.catalog_pipeline.types import (
    ENTITY_IDENTITY,
    FACT_APPLIED,
    FACT_APPROVED,
    provenance_source,
)

_IDENTITY_FIELDS = {
    "trade_name_en": "trade_name_en",
    "trade_name_ar": "trade_name_ar",
    "scientific_name": "scientific_name",
    "manufacturer": "manufacturer",
    "classification": "classification",
    "route": "route",
}
#: fact field -> the provenance field name recorded for the definition record.
_PROVENANCE_FIELD = {
    "trade_name_en": "trade_name_en",
    "trade_name_ar": "trade_name_ar",
    "scientific_name": "scientific_name",
    "manufacturer": "manufacturer",
    "classification": "classification",
    "route": "route",
}


async def _unit_for_code(session: AsyncSession, code: str) -> uuid.UUID:
    """The id of the pack unit row, creating it only if the dictionary lacks it.

    `units` has no ORM model in this repo (the schema is the source of truth and the
    seed writes it with SQL), so this follows the same path rather than inventing a
    model for a table nothing else maps.
    """
    name_ar = _unit_name_ar(code)
    row = (
        await session.execute(
            text(
                "SELECT id FROM units WHERE name_ar = :name_ar AND NOT is_deleted"
                " ORDER BY created_at, id LIMIT 1"
            ).bindparams(name_ar=name_ar)
        )
    ).scalar_one_or_none()
    if row is not None:
        return uuid.UUID(str(row))
    created = (
        await session.execute(
            text(
                "INSERT INTO units (name_ar, name_en) VALUES (:name_ar, :name_en)" " RETURNING id"
            ).bindparams(name_ar=name_ar, name_en=_unit_name_en(code))
        )
    ).scalar_one()
    return uuid.UUID(str(created))


def _unit_name_en(code: str) -> str:
    return {
        "tablet": "Tablet",
        "capsule": "Capsule",
        "strip": "Strip",
        "box": "Box",
        "blister": "Blister",
        "bottle": "Bottle",
        "vial": "Vial",
        "ampoule": "Ampoule",
        "sachet": "Sachet",
        "tube": "Tube",
        "piece": "Piece",
        "ml": "Millilitre",
        "l": "Litre",
        "mg": "Milligram",
        "g": "Gram",
    }.get(code, code.title())


def _unit_name_ar(code: str) -> str:
    return {
        "tablet": "قرص",
        "capsule": "كبسولة",
        "strip": "شريط",
        "box": "علبة",
        "blister": "بليستر",
        "bottle": "زجاجة",
        "vial": "فيال",
        "ampoule": "أمبولة",
        "sachet": "أكياس",
        "tube": "أنبوب",
        "piece": "قطعة",
        "ml": "مل",
        "l": "لتر",
        "mg": "مج",
        "g": "جم",
    }.get(code, code)


def _fact_values(facts: list[CatalogBatchFact]) -> dict[str, CatalogBatchFact]:
    return {fact.field: fact for fact in facts}


def _pack_hint(
    size_fact: CatalogBatchFact | None, unit_fact: CatalogBatchFact | None
) -> tuple[Decimal, str] | None:
    """The pack size and unit the normalize stage read out of the product name.

    A SUGGESTION, not a fact: the workbook carries no pack-size column, so this is the
    only thing the file says about how much a pack holds. It decides whether a second
    level can be stated at all, so an unreadable size is None (one level, reason
    recorded) rather than a guess of 1.
    """
    if size_fact is None or size_fact.value_json is None:
        return None
    unit = (
        unit_fact.value_json
        if unit_fact is not None and isinstance(unit_fact.value_json, str)
        else packaging_levels.PACK_UNIT
    )
    try:
        size = Decimal(str(size_fact.value_json))
    except (InvalidOperation, ValueError):
        return None
    return (size, unit)


async def _apply_pack_levels(
    session: AsyncSession,
    *,
    actor: User,
    medication: Medication,
    plan: packaging_levels.PackPlan,
) -> tuple[MedicationPackaging, list[MedicationPackaging], uuid.UUID | None]:
    """Write the levels the plan states, and the allocation under a derived one.

    Returns the REGISTERED PACK level (the only one a price may be recorded against),
    every level in level order, and the allocation record's id when there is one.

    The order inside is load-bearing: the pack row must exist before a derived level can
    name it, and the derived level must carry its figure before the allocation record can
    be compared against it — the database guards check both directions.
    """
    existing = {
        row.level: row
        for row in (
            await session.execute(
                select(MedicationPackaging)
                .where(
                    MedicationPackaging.medication_id == medication.id,
                    MedicationPackaging.is_deleted.is_(False),
                )
                .order_by(MedicationPackaging.level)
            )
        ).scalars()
    }
    written: list[MedicationPackaging] = []
    for planned in plan.levels:
        unit_id = await _unit_for_code(session, planned.unit_code)
        row = existing.get(planned.level)
        derived_from = (
            written[0].id if planned.price_kind == packaging_levels.DERIVED_ALLOCATION else None
        )
        if row is None:
            row = MedicationPackaging(
                medication_id=medication.id,
                level=planned.level,
                unit_id=unit_id,
                name_ar=planned.name_ar,
                qty_in_parent=planned.qty_in_parent,
                selling_price=planned.selling_price,
                price_source="import",
                is_sellable=True,
                is_default_sale=planned.level == 1,
                price_kind=planned.price_kind,
                derived_from_packaging_id=derived_from,
                content_source=plan.content_source,
                single_level_reason=plan.single_level_reason,
                created_by=actor.id,
                updated_by=actor.id,
            )
            session.add(row)
            await session.flush()
        else:
            # A re-import updates the shape of a level it already made, but never the
            # figure on a REGISTERED pack: a price moves by recording a version.
            row.unit_id = unit_id
            row.name_ar = planned.name_ar
            row.qty_in_parent = planned.qty_in_parent
            row.price_kind = planned.price_kind
            row.derived_from_packaging_id = derived_from
            row.content_source = plan.content_source
            row.single_level_reason = plan.single_level_reason
            # A DERIVED LEVEL'S FIGURE IS NOT SET HERE ON A RE-IMPORT. The plan divides
            # the price this batch states, but the pack row does not carry that price
            # yet - the price version that moves it is recorded further down - so
            # writing the new allocation now would leave the pack's units costing more
            # than the pack until the version lands, which the guard refuses (rightly).
            # The reprice path moves the allocation once the pack carries its price.
            row.updated_by = actor.id
            await session.flush()
        written.append(row)

    allocation_id: uuid.UUID | None = None
    if plan.allocation is not None and len(written) > 1:
        pack_row, base_row = written[0], written[-1]
        allocation = (
            await session.execute(
                select(MedicationUnitAllocation).where(
                    MedicationUnitAllocation.packaging_id == base_row.id,
                    MedicationUnitAllocation.is_deleted.is_(False),
                )
            )
        ).scalar_one_or_none()
        values = {
            "medication_id": medication.id,
            "pack_packaging_id": pack_row.id,
            "pack_price": plan.allocation.pack_price,
            "pack_content_base_units": plan.allocation.pack_content,
            "allocation_price": plan.allocation.unit_price,
            "allocated_total": plan.allocation.allocated_total,
            "unallocated_remainder": plan.allocation.unallocated_remainder,
        }
        if allocation is None:
            allocation = MedicationUnitAllocation(
                packaging_id=base_row.id,
                created_by=actor.id,
                updated_by=actor.id,
                **values,
            )
            session.add(allocation)
        else:
            # AN EXISTING ALLOCATION IS NOT REWRITTEN HERE. Its figure follows the pack
            # price, and the pack price is moved by `catalog_price_service.record_price`
            # further down this same release (which is the one place that knows the
            # write order). Rewriting it from the plan now would price the unit from a
            # pack price the row does not carry yet, and the guards would - rightly -
            # refuse the disagreement.
            allocation.updated_by = actor.id
        await session.flush()
        allocation_id = allocation.id

    return written[0], written, allocation_id


async def stage_release(
    session: AsyncSession, *, actor: User, batch: CatalogBatch, commit: bool = True
) -> dict[str, int]:
    support.require_status(batch, "approved")
    facts = list(
        (
            await session.execute(
                select(CatalogBatchFact)
                .where(CatalogBatchFact.batch_id == batch.id)
                .order_by(CatalogBatchFact.created_at, CatalogBatchFact.id)
            )
        )
        .scalars()
        .all()
    )
    approved = [fact for fact in facts if fact.status == FACT_APPROVED]
    if not approved:
        raise ApiError(
            ErrorCode.CATALOG_BATCH_STAGE, 409, message="Nothing in this batch is approved."
        )

    by_row: dict[uuid.UUID, list[CatalogBatchFact]] = defaultdict(list)
    for fact in approved:
        by_row[fact.row_id].append(fact)

    # One name space at a time: the catalog import and the CLI seed take the same
    # advisory lock, so two releases cannot create the same trade name.
    from sqlalchemy import text

    await session.execute(
        text("SELECT pg_advisory_xact_lock(:key)").bindparams(key=CATALOG_NAME_LOCK_KEY)
    )

    # The stage-time guard only refuses content that ALREADY released, because a
    # staged or abandoned attempt has to stay resumable (a killed import must not
    # lock the pharmacy out of its own file). That leaves the gap this check
    # closes: a second batch of the same bytes can be staged while the first is
    # still in review, and both would then apply that content twice. The moment
    # that matters is here, and the advisory lock above serialises releases, so a
    # concurrent release of the same content is seen rather than raced past.
    if batch.source_checksum is not None:
        already_released = (
            await session.execute(
                select(CatalogBatch.batch_code)
                .where(
                    CatalogBatch.source_checksum == batch.source_checksum,
                    CatalogBatch.status == "released",
                    CatalogBatch.is_deleted.is_(False),
                    CatalogBatch.id != batch.id,
                )
                .order_by(CatalogBatch.released_at.desc(), CatalogBatch.id.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if already_released is not None:
            raise ApiError(
                ErrorCode.CATALOG_BATCH_DUPLICATE_SOURCE,
                409,
                message="This exact source content is already released as a catalog batch.",
                details={"batch_code": already_released},
            )

    created_medications = 0
    updated_medications = 0
    prices = 0
    packs = 0
    barcodes = 0
    # WHAT THE FILE COULD AND COULD NOT STATE, counted rather than assumed: a release
    # that quietly leaves every medicine on one level looks identical to a healthy one
    # unless the report says how many got a second level and why the rest did not.
    single_levels = 0
    multi_level_medications = 0
    single_level_by_reason: dict[str, int] = {}
    allocation_remainder_total = Decimal("0.00")

    for row_facts in by_row.values():
        by_field = _fact_values(row_facts)
        name_fact = by_field.get("trade_name_en")
        if name_fact is None or not isinstance(name_fact.value_json, str):
            continue
        trade_name = name_fact.value_json.strip()
        target_id = next((fact.target_id for fact in row_facts if fact.target_id), None)

        medication: Medication | None = None
        medication_created = False
        if target_id is not None:
            medication = (
                await session.execute(
                    select(Medication).where(
                        Medication.id == target_id, Medication.is_deleted.is_(False)
                    )
                )
            ).scalar_one_or_none()

        if medication is None:
            # The name key is the catalog's identity: two rows that fold to the same
            # key are one product, even when the dedupe stage could not pair them
            # (different pack wording, a trailing connector word). Creating a second
            # row would violate uq_medications_name_key, and should: the catalog
            # cannot hold one product twice.
            folded_key = medication_name_key(trade_name)
            medication = (
                await session.execute(
                    select(Medication).where(
                        Medication.name_key == folded_key,
                        Medication.is_deleted.is_(False),
                    )
                )
            ).scalar_one_or_none()
            if medication is not None:
                updated_medications += 1
            else:
                medication = Medication(
                    trade_name=trade_name,
                    name_key=folded_key,
                    created_by=actor.id,
                    updated_by=actor.id,
                )
                session.add(medication)
                await session.flush()
                created_medications += 1
                medication_created = True

        identity_values: dict[str, Any] = {}
        for fact in row_facts:
            if fact.entity_kind != ENTITY_IDENTITY:
                continue
            if fact.field in _IDENTITY_FIELDS and fact.value_json is not None:
                identity_values[_IDENTITY_FIELDS[fact.field]] = fact.value_json

        previous_identity: CatalogProductIdentity | None = (
            await catalog_identity_service.get_identity(session, medication.id)
        )
        previous_values: dict[str, Any] = {}
        if previous_identity is not None:
            for identity_field in identity_values:
                previous_values[identity_field] = getattr(previous_identity, identity_field)

        identity: CatalogProductIdentity | None
        if identity_values:
            identity = await catalog_identity_service.upsert_identity(
                session,
                actor=actor,
                medication=medication,
                values=identity_values,
                source="import",
                commit=False,
            )
        else:
            identity = previous_identity

        if identity is not None:
            for fact in row_facts:
                if fact.entity_kind != ENTITY_IDENTITY or fact.value_json is None:
                    continue
                provenance_field = _PROVENANCE_FIELD.get(fact.field)
                if provenance_field is None:
                    continue
                await catalog_provenance_service.record_field(
                    session,
                    entity_kind="product_identity",
                    entity_id=identity.id,
                    field=provenance_field,
                    value_state=fact.value_state,
                    source_kind=provenance_source(batch.source_kind),
                    actor=actor,
                    source_ref=batch.source_ref,
                    source_url=(fact.provenance or {}).get("source_url"),
                    match_level=fact.match_level,
                    batch_id=batch.id,
                    fact_id=fact.id,
                )

        price_fact = by_field.get("selling_price")
        unit_fact = by_field.get("pack_unit")
        size_fact = by_field.get("pack_size")
        selling_price = Decimal("0")
        if price_fact is not None and price_fact.value_json is not None:
            selling_price = Decimal(str(price_fact.value_json))

        # THE LEVELS COME FROM THE PACK PRICE, NOT FROM THE UNIT THE NAME MENTIONED.
        # Before this, a box of 20 tablets became ONE level named «قرص» carrying the box
        # price, so the till said a tablet cost the box and the unit switch had nothing
        # to switch to. The plan states what the file can actually support, and says why
        # when that is a single level.
        plan = packaging_levels.plan_pack_levels(
            hint=_pack_hint(size_fact, unit_fact),
            pack_price=selling_price,
        )
        packaging, levels, _allocation_id = await _apply_pack_levels(
            session, actor=actor, medication=medication, plan=plan
        )
        if plan.is_single_level:
            single_levels += 1
            single_level_by_reason[plan.single_level_reason or "unknown"] = (
                single_level_by_reason.get(plan.single_level_reason or "unknown", 0) + 1
            )
        else:
            multi_level_medications += 1
            allocation_remainder_total += (
                plan.allocation.unallocated_remainder if plan.allocation is not None else Decimal(0)
            )

        previous_price = await catalog_price_service.current_price(
            session, packaging_id=packaging.id
        )
        if price_fact is not None and price_fact.value_json is not None:
            version = await catalog_price_service.record_price(
                session,
                # A supplier price list is not the place to stop on the first below-cost
                # row: an import that halts leaves the catalogue half-loaded, which is worse
                # than a price that is recorded and auditable. approved_kind names the
                # import, so the rows are listable afterwards (GET price-below-cost).
                acknowledge_below_cost=True,
                actor=actor,
                packaging_id=packaging.id,
                selling_price=selling_price,
                price_source="pipeline",
                approved_kind="pipeline",
                batch_id=batch.id,
                value_state=(
                    price_fact.value_state
                    if price_fact.value_state in {"verified", "partial", "own"}
                    else "partial"
                ),
                source_url=(price_fact.provenance or {}).get("source_url"),
                note=f"catalog batch {batch.batch_code}",
                commit=False,
            )
            price_fact.before_state = {
                "price_version_id": str(version.id),
                "previous_selling_price": (
                    str(previous_price.selling_price) if previous_price is not None else None
                ),
                "created_packaging": previous_price is None,
            }
            prices += 1

        # ONE PACK IDENTITY PER LEVEL, and none when the file states no size: a pack
        # identity is a claim about how much a level holds, and a level whose content
        # nobody stated is a level the completeness dashboard should count as missing
        # rather than one carrying a made-up 1.
        pack_identity: CatalogPackIdentity | None = None
        if plan.pack_content is not None:
            pack_identity = await _write_pack_identity(
                session,
                actor=actor,
                medication=medication,
                packaging=packaging,
                plan=plan,
            )
            for derived_row in levels[1:]:
                await _write_pack_identity(
                    session,
                    actor=actor,
                    medication=medication,
                    packaging=derived_row,
                    plan=plan,
                )
            for pack_fact in (size_fact, unit_fact):
                if pack_fact is None:
                    continue
                await catalog_provenance_service.record_field(
                    session,
                    entity_kind="pack_identity",
                    entity_id=pack_identity.id,
                    field=pack_fact.field,
                    value_state=pack_fact.value_state,
                    source_kind=provenance_source(batch.source_kind),
                    actor=actor,
                    source_ref=batch.source_ref,
                    source_url=(pack_fact.provenance or {}).get("source_url"),
                    match_level=pack_fact.match_level,
                    batch_id=batch.id,
                    fact_id=pack_fact.id,
                )
            packs += 1
            for pack_fact in (size_fact, unit_fact):
                if pack_fact is not None:
                    pack_fact.before_state = {"created_pack_identity": str(pack_identity.id)}

        gtin_fact = by_field.get("gtin")
        if gtin_fact is not None:
            await _apply_gtin(
                session,
                actor=actor,
                batch=batch,
                medication=medication,
                packaging=packaging,
                pack_identity=pack_identity,
                fact=gtin_fact,
            )
            if gtin_fact.value_json is not None:
                barcodes += 1

        for fact in row_facts:
            if fact.entity_kind == ENTITY_IDENTITY and fact.target_id is None:
                # Point the fact at the product it just wrote, so the ledger and a
                # later rollback can find it without re-resolving the name.
                fact.target_id = medication.id
            if fact.field == "trade_name_en":
                fact.before_state = {
                    **(fact.before_state or {}),
                    "created_medication": medication_created,
                    "medication_id": str(medication.id),
                    "previous_values": previous_values,
                }
            fact.status = FACT_APPLIED
            fact.applied_at = support.now()
            fact.updated_by = actor.id

        internal_code = None
        for fact in row_facts:
            candidate = (fact.provenance or {}).get("internal_code")
            if isinstance(candidate, str) and candidate:
                internal_code = candidate
                break
        if internal_code:
            await _record_external_code(
                session, batch=batch, internal_code=internal_code, medication_id=medication.id
            )

    batch.released_by = actor.id
    await support.advance(
        session,
        batch=batch,
        actor=actor,
        to_status="released",
        detail={
            "facts": len(approved),
            "medications_created": created_medications,
            "medications_updated": updated_medications,
            "prices": prices,
            "packs": packs,
            "barcodes": barcodes,
            "medicines_with_two_levels": multi_level_medications,
            "medicines_with_one_level": single_levels,
            "single_level_by_reason": single_level_by_reason,
            "allocation_remainder_total": str(allocation_remainder_total),
        },
    )
    await audit_service.record(
        session,
        AuditAction.CATALOG_BATCH_RELEASED,
        actor=actor,
        entity_type="catalog_batch",
        entity_id=batch.id,
        metadata={
            "batch_code": batch.batch_code,
            "facts": len(approved),
            "medications_created": created_medications,
            "medications_updated": updated_medications,
            "prices": prices,
            "packs": packs,
            "barcodes": barcodes,
        },
    )
    if commit:
        await session.flush()
    return {
        "facts": len(approved),
        "medications_created": created_medications,
        "medications_updated": updated_medications,
        "prices": prices,
        "packs": packs,
        "barcodes": barcodes,
        "medicines_with_two_levels": multi_level_medications,
        "medicines_with_one_level": single_levels,
        "single_level_by_reason": single_level_by_reason,
        "allocation_remainder_total": str(allocation_remainder_total),
    }


async def _write_pack_identity(
    session: AsyncSession,
    *,
    actor: User,
    medication: Medication,
    packaging: MedicationPackaging,
    plan: packaging_levels.PackPlan,
) -> CatalogPackIdentity:
    """The packaging identity of one level, from the plan the row was built with.

    The pack level states what the pack holds ("20 tablets"); a derived level states
    that it IS the base unit (1 of itself). Both are claims about a level, which is why
    each level gets its own record rather than the pack's being reused for the tablet.
    """
    content = plan.pack_content or Decimal("1")
    if packaging.level == 1:
        pack = PackIdentityIn(
            pack_size=content,
            pack_unit=plan.pack_unit,
            base_unit=plan.base_unit,
            base_unit_qty=content,
        )
    else:
        pack = PackIdentityIn(
            pack_size=Decimal("1"),
            pack_unit=plan.base_unit,
            base_unit=plan.base_unit,
            base_unit_qty=Decimal("1"),
        )
    return await catalog_identity_service.set_pack_identity(
        session,
        actor=actor,
        medication=medication,
        packaging=packaging,
        pack=pack,
        source="import",
        commit=False,
    )


async def _apply_gtin(
    session: AsyncSession,
    *,
    actor: User,
    batch: CatalogBatch,
    medication: Medication,
    packaging: MedicationPackaging,
    pack_identity: CatalogPackIdentity | None,
    fact: CatalogBatchFact,
) -> None:
    """Store a valid GTIN on the pack; a placeholder never reaches the catalog."""
    # A PLACEHOLDER IS ABSENCE, NOT A BARCODE, and the check digit cannot tell the difference:
    # 12345678 is a plausible number that identifies nothing. The rule lives in
    # `pilot_import.is_placeholder_barcode`, `catalog_service.add_barcode` refuses such a value,
    # and this path stores it as the absence it is - otherwise the release path was the one door
    # left open, and a staged row with a placeholder gtin became a scannable barcode.
    if fact.value_json is None or is_placeholder_barcode(str(fact.value_json)):
        # Absence is recorded as absence: a provenance row with the placeholder
        # state, and no barcode, no GTIN.
        if pack_identity is not None:
            await catalog_provenance_service.record_field(
                session,
                entity_kind="pack_identity",
                entity_id=pack_identity.id,
                field="gtin",
                value_state="placeholder",
                source_kind=provenance_source(batch.source_kind),
                actor=actor,
                source_ref=batch.source_ref,
                batch_id=batch.id,
                fact_id=fact.id,
            )
        fact.before_state = {
            **(fact.before_state or {}),
            "gtin_stored": False,
            "pack_identity_id": str(pack_identity.id) if pack_identity is not None else None,
        }
        return

    gtin = str(fact.value_json)
    if not await catalog_identity_service.gtin_is_valid(session, gtin):
        raise ApiError(
            ErrorCode.GTIN_INVALID,
            422,
            message=f"Fact {fact.id} carries a GTIN that fails its check digit.",
        )
    existing = (
        await session.execute(select(MedicationBarcode).where(MedicationBarcode.barcode == gtin))
    ).scalar_one_or_none()
    if existing is not None and existing.medication_id != medication.id:
        raise ApiError(
            ErrorCode.BARCODE_TAKEN,
            409,
            message=f"The barcode {gtin} already belongs to another medication.",
        )
    if existing is None:
        existing = MedicationBarcode(
            medication_id=medication.id,
            packaging_id=packaging.id,
            barcode=gtin,
            barcode_type="EAN13" if len(gtin) == 13 else "GTIN14",
            is_primary=True,
            created_by=actor.id,
        )
        session.add(existing)
        await session.flush()
        fact.before_state = {
            **(fact.before_state or {}),
            "created_barcode": str(existing.id),
            "pack_identity_id": str(pack_identity.id) if pack_identity is not None else None,
        }
    if pack_identity is not None:
        pack_identity.gtin = gtin
        pack_identity.primary_barcode_id = existing.id
        await session.flush()
        await catalog_provenance_service.record_field(
            session,
            entity_kind="pack_identity",
            entity_id=pack_identity.id,
            field="gtin",
            value_state=fact.value_state,
            source_kind=provenance_source(batch.source_kind),
            actor=actor,
            source_ref=batch.source_ref,
            source_url=(fact.provenance or {}).get("source_url"),
            match_level=fact.match_level,
            batch_id=batch.id,
            fact_id=fact.id,
        )


async def _record_external_code(
    session: AsyncSession, *, batch: CatalogBatch, internal_code: str, medication_id: uuid.UUID
) -> None:
    existing = (
        await session.execute(
            select(CatalogExternalCode).where(
                CatalogExternalCode.source_kind == batch.source_kind,
                CatalogExternalCode.external_code == internal_code,
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        session.add(
            CatalogExternalCode(
                source_kind=batch.source_kind,
                external_code=internal_code,
                medication_id=medication_id,
                batch_id=batch.id,
            )
        )
    elif existing.medication_id != medication_id:
        existing.medication_id = medication_id
        existing.batch_id = batch.id
    await session.flush()
