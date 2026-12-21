"""'reviewed' is a human claim, and the database now enforces it.

Before 20261216000100 three writers produced reviewed rows without a person: the
catalog save hook, the catalogue import, and two SQL migrations that compared
names. The code already classified every one of those sources as machine-extracted
while the column said reviewed - two answers for one row.

The test that matters is the forgery: an import-path write claiming a review must
fail at the database, not be caught by a reviewer reading code.
"""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from pharmaos_api.models import DdiIngredient, Medication


async def _pair(db_session) -> tuple[uuid.UUID, str]:
    ingredient_id = f"ing_rxcui_{uuid.uuid4().hex[:8]}"
    db_session.add(
        DdiIngredient(
            ingredient_id=ingredient_id, name="Amoxicillin", identity_status="rxnorm_observed"
        )
    )
    med = Medication(trade_name=f"Guard {uuid.uuid4().hex[:6]}", is_active=True)
    db_session.add(med)
    await db_session.commit()
    return med.id, ingredient_id


async def _insert(db_session, medication_id, ingredient_id, status, source) -> None:
    await db_session.execute(
        text(
            "INSERT INTO medication_ingredients"
            " (medication_id, ingredient_id, mapping_status, mapping_source)"
            " VALUES (:med, :ing, :status, :source)"
        ).bindparams(med=medication_id, ing=ingredient_id, status=status, source=source)
    )
    await db_session.commit()


@pytest.mark.asyncio
async def test_import_path_cannot_forge_a_review(db_session) -> None:
    medication_id, ingredient_id = await _pair(db_session)

    with pytest.raises(IntegrityError):
        await _insert(
            db_session, medication_id, ingredient_id, "reviewed", "catalog_exact_ingredient_sync"
        )

    await db_session.rollback()


@pytest.mark.asyncio
async def test_migration_name_match_cannot_forge_a_review(db_session) -> None:
    medication_id, ingredient_id = await _pair(db_session)

    with pytest.raises(IntegrityError):
        await _insert(
            db_session,
            medication_id,
            ingredient_id,
            "reviewed",
            "ddi_dataset_v0.4.0_scientific_match",
        )

    await db_session.rollback()


@pytest.mark.asyncio
async def test_a_machine_match_lands_pending_and_is_allowed(db_session) -> None:
    medication_id, ingredient_id = await _pair(db_session)

    await _insert(
        db_session, medication_id, ingredient_id, "pending_review", "catalog_exact_ingredient_sync"
    )

    status = (
        await db_session.execute(
            text(
                "SELECT mapping_status FROM medication_ingredients WHERE medication_id = :med"
            ).bindparams(med=medication_id)
        )
    ).scalar_one()
    assert status == "pending_review"


@pytest.mark.asyncio
async def test_the_pharmacist_editor_can_still_write_reviewed(db_session) -> None:
    medication_id, ingredient_id = await _pair(db_session)

    await _insert(db_session, medication_id, ingredient_id, "reviewed", "manual_pharmacist_review")

    status = (
        await db_session.execute(
            text(
                "SELECT mapping_status FROM medication_ingredients WHERE medication_id = :med"
            ).bindparams(med=medication_id)
        )
    ).scalar_one()
    assert status == "reviewed"
