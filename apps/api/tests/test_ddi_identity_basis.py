"""How the identity behind an interaction check was established.

The three states are the whole point: reviewed by a pharmacist, matched by a
machine, and no mapping at all. The third is not a negative result - a medicine
the system could not check and one it checked and found clean are different
facts, and the panel must not print them the same way.
"""

import uuid

import pytest
from sqlalchemy import text

from pharmaos_api.models import DdiIngredient, Medication
from pharmaos_api.services import ddi_service


async def _medication(db_session) -> uuid.UUID:
    med = Medication(trade_name=f"Basis {uuid.uuid4().hex[:6]}", is_active=True)
    db_session.add(med)
    await db_session.commit()
    return med.id


async def _ingredient(db_session) -> str:
    ingredient_id = f"ing_rxcui_{uuid.uuid4().hex[:8]}"
    db_session.add(
        DdiIngredient(
            ingredient_id=ingredient_id, name="Metformin", identity_status="rxnorm_observed"
        )
    )
    await db_session.commit()
    return ingredient_id


async def _map(db_session, medication_id, ingredient_id, status, source) -> None:
    await db_session.execute(
        text(
            "INSERT INTO medication_ingredients"
            " (medication_id, ingredient_id, mapping_status, mapping_source)"
            " VALUES (:med, :ing, :status, :source)"
        ).bindparams(med=medication_id, ing=ingredient_id, status=status, source=source)
    )
    await db_session.commit()


@pytest.mark.asyncio
async def test_no_mapping_is_not_checkable(db_session) -> None:
    medication_id = await _medication(db_session)

    basis = await ddi_service.load_identity_basis(db_session, [medication_id])

    assert basis[medication_id] == ddi_service.IDENTITY_MISSING


@pytest.mark.asyncio
async def test_a_pharmacist_mapping_is_reviewed(db_session) -> None:
    medication_id = await _medication(db_session)
    await _map(
        db_session,
        medication_id,
        await _ingredient(db_session),
        "reviewed",
        "manual_pharmacist_review",
    )

    basis = await ddi_service.load_identity_basis(db_session, [medication_id])

    assert basis[medication_id] == ddi_service.IDENTITY_REVIEWED


@pytest.mark.asyncio
async def test_one_machine_match_makes_the_medicine_machine_matched(db_session) -> None:
    medication_id = await _medication(db_session)
    await _map(
        db_session,
        medication_id,
        await _ingredient(db_session),
        "reviewed",
        "manual_pharmacist_review",
    )
    await _map(
        db_session,
        medication_id,
        await _ingredient(db_session),
        "pending_review",
        "catalog_exact_ingredient_sync",
    )

    basis = await ddi_service.load_identity_basis(db_session, [medication_id])

    assert basis[medication_id] == ddi_service.IDENTITY_MACHINE


@pytest.mark.asyncio
async def test_a_rejected_mapping_does_not_count_as_identity(db_session) -> None:
    medication_id = await _medication(db_session)
    await _map(
        db_session,
        medication_id,
        await _ingredient(db_session),
        "rejected",
        "manual_pharmacist_review",
    )

    basis = await ddi_service.load_identity_basis(db_session, [medication_id])

    assert basis[medication_id] == ddi_service.IDENTITY_MISSING


def test_a_basket_reports_its_weakest_link() -> None:
    assert (
        ddi_service.weakest_identity_basis(["reviewed", "reviewed"])
        == ddi_service.IDENTITY_REVIEWED
    )
    assert (
        ddi_service.weakest_identity_basis(["reviewed", "machine"]) == ddi_service.IDENTITY_MACHINE
    )
    assert (
        ddi_service.weakest_identity_basis(["machine", "missing"]) == ddi_service.IDENTITY_MISSING
    )
    assert ddi_service.weakest_identity_basis([]) is None
