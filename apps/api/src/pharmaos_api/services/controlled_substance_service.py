"""The controlled-substance dispensing register (P2-M8).

Written automatically by sales_service — one row per FEFO batch slice of a
controlled_substance=true medication, regardless of prescription linkage. The
table itself is append-only at the DB level (migration 1800's trigger); there
is deliberately no update/delete function here.
"""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.models import (
    ControlledSubstanceLog,
    Customer,
    Invoice,
    Medication,
    MedicationBatch,
    MedicationPackaging,
    Prescription,
    User,
)
from pharmaos_api.models.privacy import DataSubject
from pharmaos_api.services import audit_service

MAX_PAGE_SIZE = 100


async def record_dispense(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    medication_id: uuid.UUID,
    batch_id: uuid.UUID,
    invoice_id: uuid.UUID,
    invoice_item_id: uuid.UUID,
    quantity_dispensed: Decimal,
    prescription_id: uuid.UUID | None = None,
) -> ControlledSubstanceLog:
    """Append one register row + audit controlled_substance.dispensed — NO
    commit (runs inside the sale's transaction, atomic with the sale)."""
    log = ControlledSubstanceLog(
        branch_id=branch_id,
        medication_id=medication_id,
        batch_id=batch_id,
        invoice_id=invoice_id,
        invoice_item_id=invoice_item_id,
        prescription_id=prescription_id,
        quantity_dispensed=quantity_dispensed,
        dispensed_by=actor.id,
    )
    session.add(log)
    await audit_service.record(
        session,
        AuditAction.CONTROLLED_SUBSTANCE_DISPENSED,
        actor=actor,
        branch_id=branch_id,
        entity_type="controlled_substance_log",
        # log.id is unresolved pre-flush; invoice_item_id in metadata already
        # identifies the exact event.
        entity_id=None,
        metadata={
            "medication_id": str(medication_id),
            "batch_id": str(batch_id),
            "invoice_id": str(invoice_id),
            "invoice_item_id": str(invoice_item_id),
            "quantity_dispensed": str(quantity_dispensed),
            "prescription_id": str(prescription_id) if prescription_id else None,
        },
    )
    return log


async def list_log(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    medication_id: uuid.UUID | None = None,
    unlinked_only: bool = False,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[dict[str, object]], int]:
    """Read model for the register view (controlled_substances.view). Joins in
    the human-facing references (batch number, invoice number, dispensing
    user's name) — a compliance register showing raw UUIDs would be useless to
    the pharmacist reviewing it. Every joined FK is NOT NULL and never
    hard-deleted, so a plain INNER JOIN is safe."""
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    conditions = [ControlledSubstanceLog.branch_id == branch_id]
    if medication_id is not None:
        conditions.append(ControlledSubstanceLog.medication_id == medication_id)
    # THE COMPLIANCE QUESTION. "What did we dispense without a document, and when" is what an
    # inspector asks first, and the register could not be asked it: the only filter was the drug,
    # and the «بدون وصفة» badge existed per row with no way to collect those rows.
    if unlinked_only:
        conditions.append(ControlledSubstanceLog.prescription_id.is_(None))
    if date_from is not None:
        conditions.append(
            ControlledSubstanceLog.created_at >= dt.datetime.combine(date_from, dt.time.min)
        )
    if date_to is not None:
        # INCLUSIVE END: a register asked for the 19th must include everything dispensed on the
        # 19th, and `created_at <= the 19th at 00:00` would silently drop a whole day.
        conditions.append(
            ControlledSubstanceLog.created_at
            < dt.datetime.combine(date_to + dt.timedelta(days=1), dt.time.min)
        )
    total = (
        await session.execute(select(func.count(ControlledSubstanceLog.id)).where(*conditions))
    ).scalar_one()
    # THE UNIT, THE PATIENT AND THE PRESCRIPTION'S OWNER, because a register row that says «10»
    # and «linked prescription» answers none of the questions an inspector asks. `quantity_dispensed`
    # is counted in the smallest unit the product can be split into, so the unit's name travels with
    # it; the patient and the prescribing doctor come from the linked prescription, which is null for
    # a dispense that has none - and that null is the fact the register exists to record.
    unit_name = (
        select(MedicationPackaging.name_ar)
        .where(
            MedicationPackaging.medication_id == ControlledSubstanceLog.medication_id,
            MedicationPackaging.is_deleted.is_(False),
        )
        .order_by(MedicationPackaging.level.desc())
        .limit(1)
        .scalar_subquery()
    )
    rows = (
        await session.execute(
            select(
                ControlledSubstanceLog,
                Medication,
                User,
                Invoice,
                MedicationBatch,
                unit_name,
                DataSubject.full_name,
                Prescription.doctor_name,
                Prescription.prescription_date,
            )
            .join(Medication, Medication.id == ControlledSubstanceLog.medication_id)
            .join(User, User.id == ControlledSubstanceLog.dispensed_by)
            .join(Invoice, Invoice.id == ControlledSubstanceLog.invoice_id)
            .join(MedicationBatch, MedicationBatch.id == ControlledSubstanceLog.batch_id)
            .outerjoin(Prescription, Prescription.id == ControlledSubstanceLog.prescription_id)
            .outerjoin(Customer, Customer.id == Prescription.customer_id)
            .outerjoin(DataSubject, DataSubject.id == Customer.subject_id)
            .where(*conditions)
            .order_by(ControlledSubstanceLog.created_at.desc(), ControlledSubstanceLog.id)
            .offset(max(skip, 0))
            .limit(capped)
        )
    ).all()
    return [
        {
            "id": str(log.id),
            "medication_id": str(log.medication_id),
            "trade_name": medication.trade_name,
            "trade_name_ar": medication.trade_name_ar,
            "batch_id": str(log.batch_id),
            "batch_number": batch.batch_number,
            "invoice_id": str(log.invoice_id),
            "invoice_number": invoice.invoice_number,
            "prescription_id": str(log.prescription_id) if log.prescription_id else None,
            "quantity_dispensed": str(log.quantity_dispensed),
            "unit_name": unit,
            "dispensed_by": str(log.dispensed_by),
            "dispensed_by_name": user.full_name,
            "customer_name": customer_name,
            "prescription_doctor_name": doctor_name,
            "prescription_date": prescription_date.isoformat() if prescription_date else None,
            "created_at": log.created_at.isoformat(),
        }
        for log, medication, user, invoice, batch, unit, customer_name, doctor_name, prescription_date in rows
    ], int(total)
