"""Reversing an import: allowed while nothing it brought in has moved, refused after.

The wizard imports through POST /catalog/import, which writes real stock. A pharmacy that uploads
the
wrong file - the wrong branch, a stale export, a duplicate - has one safe move, and "import the
corrected file" is not it: the first import's stock is still on the shelf and the second file's
quantities would land on top of it.

The condition is the whole design, so it is what these tests measure:
  * untouched  -> the stock goes back out, the job records who and why, the cache is recomputed;
  * consumed   -> refused, with the reason that it is no longer a correction but an adjustment.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select, text

from pharmaos_api.db import get_session_factory
from pharmaos_api.models import CatalogImportJob, MedicationBatch, StockMovement, User
from pharmaos_api.services import catalog_import_jobs
from tests.test_printing_m9 import branch
from tests.test_till_printers import _admin_login
from tests.workbook_fixtures import workbook_bytes

# pytest resolves fixtures by name, so a test signature may take `branch` as a parameter; naming it
# here keeps that from reading as a redefinition.
REEXPORTED_FIXTURES = (branch,)


async def _import(client, branch, seeded_user):
    """Import a workbook through the pharmacy's own route and return the job that wrote it."""
    csrf = await _admin_login(client, seeded_user)
    raw = workbook_bytes(branch_name=branch.name, unique_barcodes=True)
    imported = await client.post(
        "/api/v1/catalog/import",
        headers={"X-CSRF-Token": csrf},
        data={"branch_id": str(branch.id), "dry_run": "false"},
        files={"file": ("أصناف.xlsx", raw, "application/octet-stream")},
    )
    assert imported.status_code == 200, imported.text
    body = imported.json()["data"]
    assert body["outcome"] == "applied", body["rejected"]

    async with get_session_factory()() as session:
        row = (await session.execute(text("""
                    SELECT reference_id FROM stock_movements sm
                      JOIN medication_batches b ON b.id = sm.batch_id
                     WHERE b.branch_id = :branch
                       AND sm.reference_type = 'catalog_import'
                       AND sm.reference_id IS NOT NULL
                     ORDER BY sm.created_at DESC
                     LIMIT 1
                    """).bindparams(branch=branch.id))).first()
    assert row is not None, "the import wrote no movement naming its job"
    return row[0]


async def _state(branch_id):
    async with get_session_factory()() as session:
        batches = (
            await session.execute(
                select(MedicationBatch.quantity, MedicationBatch.id).where(
                    MedicationBatch.branch_id == branch_id
                )
            )
        ).all()
        movements = (
            await session.execute(
                text(
                    "SELECT movement_type, quantity_delta FROM stock_movements sm "
                    "JOIN medication_batches b ON b.id = sm.batch_id WHERE b.branch_id = :br"
                ).bindparams(br=branch_id)
            )
        ).all()
        cache = (
            await session.execute(
                text(
                    "SELECT coalesce(sum(cached_quantity), 0) FROM branch_inventory "
                    "WHERE branch_id = :br"
                ).bindparams(br=branch_id)
            )
        ).scalar_one()
    return batches, movements, cache


async def test_an_untouched_import_reverses_and_the_stock_goes_back_out(
    client, branch, seeded_user
):
    job_id = await _import(client, branch, seeded_user)
    before, _, _ = await _state(branch.id)
    assert before and any(
        q > 0 for q, _ in before
    ), "the import wrote no stock, so this proves nothing"

    async with get_session_factory()() as session:
        job = await session.get(CatalogImportJob, job_id)
        assert job is not None
        actor = (
            await session.execute(select(User).where(User.username == seeded_user["username"]))
        ).scalar_one()
        result = await catalog_import_jobs.reverse_import(
            session, actor=actor, job=job, reason="the wrong file was uploaded"
        )
        await session.commit()

    assert result["batches"] > 0
    after, movements, cache = await _state(branch.id)
    # THE BATCHES GO TO ZERO, NOT AWAY: a deleted batch takes its movement history's subject
    # with it.
    assert len(after) == len(before), "a reversal deleted batches instead of zeroing them"
    assert all(q == 0 for q, _ in after), f"stock survived the reversal: {after}"
    # THE LEDGER NETS TO ZERO, and both rows stay: the opening and its reversal.
    opening = sum(d for t, d in movements if t == "opening_in")
    assert opening == 0, f"the opening_in bucket does not net to zero: {opening}"
    assert len([t for t, _ in movements if t == "opening_in"]) == 2 * len(after)
    # THE CACHE IS DERIVED AND MUST AGREE with the sum of the active batches.
    assert cache == 0, f"branch_inventory still holds {cache}"

    async with get_session_factory()() as session:
        job = await session.get(CatalogImportJob, job_id)
        assert job.reversed_at is not None and job.reversed_by is not None
        assert job.reversed_reason == "the wrong file was uploaded"
        # And once only: a second reversal is refused rather than posting another pair.
        with pytest.raises(Exception) as again:
            await catalog_import_jobs.reverse_import(
                session,
                actor=job.reversed_by and job.reversed_by or uuid.uuid4(),
                job=job,
                reason="x",
            )
        assert "already been reversed" in str(again.value)


async def test_an_import_with_sold_stock_is_refused_and_nothing_changes(
    client, branch, seeded_user
):
    job_id = await _import(client, branch, seeded_user)
    before, movements_before, _ = await _state(branch.id)

    # One unit of one of those batches goes out, the way a sale would take it.
    async with get_session_factory()() as session:
        batch = (
            await session.execute(
                select(MedicationBatch)
                .where(MedicationBatch.branch_id == branch.id)
                .order_by(MedicationBatch.batch_number)
                .limit(1)
            )
        ).scalar_one()
        session.add(
            StockMovement(
                branch_id=branch.id,
                batch_id=batch.id,
                movement_type="sale_out",
                quantity_delta=-1,
                reference_type="invoice",
                created_by=None,
                updated_by=None,
            )
        )
        await session.commit()

    async with get_session_factory()() as session:
        job = await session.get(CatalogImportJob, job_id)
        actor = (
            await session.execute(select(User).where(User.username == seeded_user["username"]))
        ).scalar_one()
        with pytest.raises(Exception) as refused:
            await catalog_import_jobs.reverse_import(
                session, actor=actor, job=job, reason="wrong file"
            )
        message = str(refused.value)
        assert "stock from it has moved" in message
        assert "inventory adjustment" in message
        await session.rollback()

    after, movements_after, _ = await _state(branch.id)
    assert after == before, "a refused reversal changed the batches"
    assert len(movements_after) == len(movements_before) + 1, "the refusal wrote a movement"
    async with get_session_factory()() as session:
        job = await session.get(CatalogImportJob, job_id)
        assert job.reversed_at is None, "a refused reversal marked the import reversed"
