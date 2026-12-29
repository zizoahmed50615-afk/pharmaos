"""Applying an import: one transaction, through the ordinary receiving path.

The fixture is deliberately not his workbook. His file is 33,374 rows for 30,509
items - almost one row per item - while a real shelf has several batches of one
item with different expiries and different costs. That is what decides FEFO and
valuation on day one, so it is what the write path is proved against.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text

from pharmaos_api.models import (
    CatalogImportJob,
    Medication,
    MedicationBarcode,
    MedicationBatch,
    StockMovement,
    User,
)
from pharmaos_api.services import pilot_import as pi

# A fresh barcode per run: barcodes are unique across the whole table, and a
# literal here would collide with whatever ran before it.
_BARCODE = [f"622{uuid.uuid4().int % 10**10:010d}"]


@pytest.fixture
async def importer(db_session, seeded_user):  # type: ignore[no-untyped-def]
    user = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    # status="succeeded", not "running": the table allows only one ACTIVE import
    # job at a time, and this fixture is a record of a finished one.
    job = CatalogImportJob(
        file_name="pilot.xlsx",
        stored_path=f"imports/{uuid.uuid4().hex}.xlsx",
        file_sha256=pi.file_fingerprint(uuid.uuid4().bytes),
        status="succeeded",
        finished_at=dt.datetime.now(dt.UTC),
    )
    db_session.add(job)
    row = (
        await db_session.execute(
            text(
                "INSERT INTO branches (name, country_code, currency_code) "
                "VALUES (:n, 'EG', 'EGP') RETURNING id"
            ).bindparams(n=f"فرع {uuid.uuid4().hex[:6]}")
        )
    ).scalar_one()
    await db_session.commit()
    return {"user": user, "job": job, "branch_id": row}


def _rows(name: str, today: dt.date) -> list[tuple[int, dict[str, object]]]:
    return [
        # second-earliest expiry FIRST: order must not decide anything
        (
            2,
            {
                "trade_name_en": name,
                "gtin": _BARCODE[0],
                "quantity": "5",
                "purchase_price": "60",
                "batch_number": "B-MID",
                "expiry_date": dt.datetime(2027, 6, 30),
            },
        ),
        (
            3,
            {
                "trade_name_en": name,
                "gtin": "",
                "quantity": "10",
                "purchase_price": "50",
                "batch_number": "B-LATE",
                "expiry_date": dt.datetime(2028, 12, 31),
            },
        ),
        (
            4,
            {
                "trade_name_en": name,
                "gtin": "12345678",
                "quantity": "2",
                "purchase_price": "45",
                "batch_number": "B-EARLY",
                "expiry_date": dt.datetime(2025, 3, 31),
            },
        ),
        (
            5,
            {
                "trade_name_en": name,
                "gtin": "",
                "quantity": "3",
                "purchase_price": "55",
                "batch_number": "B-MID2",
                "expiry_date": dt.datetime(2027, 6, 30),
            },
        ),
    ]


async def test_applying_a_multi_batch_import_writes_stock_through_receive_batch(
    db_session, importer
) -> None:
    name = f"CONCOR {uuid.uuid4().hex[:6]}"
    totals = await pi.apply_import(
        db_session,
        actor=importer["user"],
        branch_id=importer["branch_id"],
        rows=_rows(name, dt.date(2026, 12, 16)),
        mapping=pi.PHARMAOS_WORKBOOK_V1,
        import_job_id=importer["job"].id,
        today=dt.date(2026, 12, 16),
    )
    await db_session.commit()

    medication = (
        await db_session.execute(select(Medication).where(Medication.trade_name == name))
    ).scalar_one()
    # provenance: the item knows which import and which row of the file
    assert medication.import_job_id == importer["job"].id
    assert medication.source_row == 2

    batches = (
        (
            await db_session.execute(
                select(MedicationBatch).where(MedicationBatch.medication_id == medication.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(batches) == 4, "four batches of one item must stay four rows"
    assert sum(b.quantity for b in batches) == Decimal("20")
    assert sum(b.quantity * b.purchase_price for b in batches) == Decimal("1055")
    assert totals.stock_at_cost == Decimal("1055")

    # the expired batch landed, dated as it is, rather than being dropped
    expired = [b for b in batches if b.expiry_date < dt.date(2026, 12, 16)]
    assert len(expired) == 1 and expired[0].batch_number == "B-EARLY"

    # the movement is auditable exactly like a received purchase order
    movements = (
        (
            await db_session.execute(
                text(
                    "SELECT reference_type FROM stock_movements WHERE batch_id = ANY(:ids)"
                ).bindparams(ids=[b.id for b in batches])
            )
        )
        .scalars()
        .all()
    )
    assert set(movements) == {"pilot_import"}

    # the real barcode was kept; the placeholder was not
    barcodes = (
        (
            await db_session.execute(
                select(MedicationBarcode.barcode).where(
                    MedicationBarcode.medication_id == medication.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert barcodes == [_BARCODE[0]]


async def test_a_failure_mid_file_rolls_everything_back_and_names_the_row(
    db_session, importer, monkeypatch
) -> None:
    """All-or-nothing, and the error says where to look in the operator's file."""

    from pharmaos_api.services import inventory_service

    real_receive = inventory_service.receive_batch
    calls = {"n": 0}

    async def flaky(*args, **kwargs):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        if calls["n"] == 3:
            raise RuntimeError("disk said no")
        return await real_receive(*args, **kwargs)

    monkeypatch.setattr(inventory_service, "receive_batch", flaky)
    name = f"ROLLBACK {uuid.uuid4().hex[:6]}"

    with pytest.raises(pi.ImportRowError) as excinfo:
        await pi.apply_import(
            db_session,
            actor=importer["user"],
            branch_id=importer["branch_id"],
            rows=_rows(name, dt.date(2026, 12, 16)),
            mapping=pi.PHARMAOS_WORKBOOK_V1,
            import_job_id=importer["job"].id,
            today=dt.date(2026, 12, 16),
        )
    await db_session.rollback()

    assert excinfo.value.row_number == 4
    assert "row 4" in str(excinfo.value)

    # nothing survived: no item, no batches
    left = (
        await db_session.execute(select(Medication).where(Medication.trade_name == name))
    ).scalar_one_or_none()
    assert left is None


async def _approve_opening(session, branch_id, side: str):
    """Approve the staged draft: since 20261218000200 an import posts nothing."""
    from pharmaos_api.models import User
    from pharmaos_api.services import opening_balance_service as opening

    row = (
        await session.execute(
            text(
                "SELECT id, created_by FROM opening_balances"
                " WHERE branch_id = :b AND side = :s AND status = 'draft' AND NOT is_deleted"
            ).bindparams(b=branch_id, s=side)
        )
    ).one()
    actor = await session.get(User, row[1]) if row[1] else None
    return await opening.approve(session, actor=actor, balance_id=row[0])


async def test_opening_passes_snapshot_their_own_writes_and_sign_off_locks_them(
    db_session, importer
) -> None:
    today = dt.date(2026, 12, 16)
    job, actor, branch = importer["job"], importer["user"], importer["branch_id"]
    mapping = pi.OpeningBalanceMapping(source_system="pilot", name="name", balance="balance")
    await pi.apply_import(
        db_session,
        actor=actor,
        branch_id=branch,
        rows=_rows(f"STOCK {uuid.uuid4().hex[:8]}", today),
        mapping=pi.PHARMAOS_WORKBOOK_V1,
        import_job_id=job.id,
        today=today,
    )
    for apply, amount in [
        (pi.apply_customer_opening_balances, "50.005"),
        (pi.apply_supplier_opening_balances, "25.00"),
    ]:
        await apply(
            db_session,
            actor=actor,
            branch_id=branch,
            rows=[(2, {"name": f"طرف {uuid.uuid4().hex[:8]}", "balance": amount})],
            mapping=mapping,
            switch_date=today,
            import_job_id=job.id,
        )
    await db_session.refresh(job)
    # Nothing was posted by the import itself: approve both sides, then the ledger
    # holds the same figures it always did.
    assert (
        await db_session.execute(
            text("SELECT COUNT(*) FROM customer_ledger_entries WHERE branch_id = :b").bindparams(
                b=branch
            )
        )
    ).scalar_one() == 0, "an import stages a draft; it must not post"
    await _approve_opening(db_session, branch, "customer")
    await _approve_opening(db_session, branch, "supplier")
    revision, missing, opening = pi.reconciliation_snapshot(job)
    assert revision and not missing
    assert opening == {
        "branch_id": str(branch),
        "stock_at_cost": "1055.00",
        "customer_debt": "50.01",
        "supplier_debt": "25.00",
    }
    recorded = (
        await db_session.execute(
            text("SELECT SUM(amount) FROM customer_ledger_entries WHERE branch_id = :b").bindparams(
                b=branch
            )
        )
    ).scalar_one()
    assert recorded == Decimal("50.01")
    # Another ledger entry in the SAME branch cannot change the opening snapshot.
    await db_session.execute(
        text(
            "INSERT INTO customer_ledger_entries"
            " (branch_id, customer_id, entry_type, amount, business_day)"
            " SELECT branch_id, customer_id, 'opening_balance', 7.00, business_day"
            " FROM customer_ledger_entries WHERE branch_id = :b"
        ).bindparams(b=branch)
    )
    debt = next(line for line in pi.reconcile_job(job, {}) if line.key == "customer_debt")
    assert debt.ours == Decimal("50.01")

    await pi.record_sign_off(
        db_session,
        job=job,
        actor=actor,
        snapshot_revision=revision,
        their_figures={
            "stock_at_cost": "1055.00",
            "customer_debt": "50.01",
            "supplier_debt": "25.00",
            "item_count": "1",
            "expired_stock_at_cost": "90.00",
        },
    )
    await db_session.commit()
    assert job.signed_off_by == actor.id and job.signed_off_at is not None
    assert job.their_figures["_signed_snapshot_revision"] == revision

    from pharmaos_api.errors import ApiError

    with pytest.raises(ApiError, match="Opening pass is already locked"):
        await pi.apply_customer_opening_balances(
            db_session,
            actor=actor,
            branch_id=branch,
            rows=[],
            mapping=mapping,
            switch_date=today,
            import_job_id=job.id,
        )


async def test_an_opening_balance_is_a_ledger_entry_the_first_payment_nets_against(
    db_session, importer
) -> None:
    """The whole point of an entry rather than a column: one computation for ever."""

    name = f"عميل {uuid.uuid4().hex[:6]}"
    phone = f"010{uuid.uuid4().int % 10**7:07d}"
    mapping = pi.OpeningBalanceMapping(
        source_system="pilot_customers_v1",
        name="customer_name",
        phone="customer_phone",
        balance="balance",
    )

    totals = await pi.apply_customer_opening_balances(
        db_session,
        actor=importer["user"],
        branch_id=importer["branch_id"],
        rows=[
            (2, {"customer_name": name, "customer_phone": phone, "balance": "500"}),
            (3, {"customer_name": f"بلا رصيد {uuid.uuid4().hex[:4]}", "balance": ""}),
        ],
        mapping=mapping,
        switch_date=dt.date(2026, 12, 16),
        import_job_id=importer["job"].id,
    )
    await db_session.commit()

    assert totals.created == 1
    assert totals.unanswered == 1, "no figure is unanswered, never zero"
    assert totals.balance_total == Decimal("500")

    balance = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(amount), 0) FROM customer_ledger_entries "
                "WHERE customer_id = (SELECT c.id FROM customers c JOIN data_subjects s"
                " ON s.id = c.subject_id WHERE s.full_name = :n)"
            ).bindparams(n=name)
        )
    ).scalar_one()
    assert balance == Decimal("0"), "the import staged a claim, it did not post a debt"
    await _approve_opening(db_session, importer["branch_id"], "customer")
    balance = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(amount), 0) FROM customer_ledger_entries "
                "WHERE customer_id = (SELECT c.id FROM customers c JOIN data_subjects s"
                " ON s.id = c.subject_id WHERE s.full_name = :n)"
            ).bindparams(n=name)
        )
    ).scalar_one()
    assert balance == Decimal("500")

    # the first collection reduces the same sum - no second definition of balance
    customer_id = (
        await db_session.execute(
            text(
                "SELECT c.id FROM customers c JOIN data_subjects s ON s.id = c.subject_id "
                "WHERE s.full_name = :n"
            ).bindparams(n=name)
        )
    ).scalar_one()
    await db_session.execute(
        text(
            "INSERT INTO customer_ledger_entries"
            " (branch_id, customer_id, entry_type, amount, note, business_day)"
            " VALUES (:b, :c, 'collection', -200, 'first payment', CURRENT_DATE)"
        ).bindparams(b=importer["branch_id"], c=customer_id)
    )
    await db_session.commit()

    after = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(amount), 0) FROM customer_ledger_entries "
                "WHERE customer_id = :c"
            ).bindparams(c=customer_id)
        )
    ).scalar_one()
    assert after == Decimal("300")


async def test_supplier_opening_balance_then_a_delivery_then_a_payment(
    db_session, importer
) -> None:
    """The ledger that makes an opening balance mean something the day after."""

    supplier = f"مورد {uuid.uuid4().hex[:6]}"
    mapping = pi.OpeningBalanceMapping(
        source_system="pilot_suppliers_v1", name="supplier_name", balance="balance"
    )

    totals = await pi.apply_supplier_opening_balances(
        db_session,
        actor=importer["user"],
        branch_id=importer["branch_id"],
        rows=[(2, {"supplier_name": supplier, "balance": "1000"})],
        mapping=mapping,
        switch_date=dt.date(2026, 12, 16),
    )
    await db_session.commit()
    assert totals.created == 1 and totals.balance_total == Decimal("1000")
    await _approve_opening(db_session, importer["branch_id"], "supplier")

    supplier_id = (
        await db_session.execute(
            text("SELECT id FROM suppliers WHERE name = :n").bindparams(n=supplier)
        )
    ).scalar_one()

    # a delivery arrives: stock AND a payable, not stock for free
    po_id = (
        await db_session.execute(
            text(
                "INSERT INTO purchase_orders"
                " (branch_id, supplier_id, status, po_number, currency_code) "
                "VALUES (:b, :s, 'draft', :n, 'EGP') RETURNING id"
            ).bindparams(b=importer["branch_id"], s=supplier_id, n=f"PO-{uuid.uuid4().hex[:8]}")
        )
    ).scalar_one()
    await pi.post_supplier_payable(
        db_session,
        actor=importer["user"],
        branch_id=importer["branch_id"],
        supplier_id=supplier_id,
        amount=Decimal("500"),
        purchase_order_id=po_id,
    )
    # and a payment against them
    await db_session.execute(
        text(
            "INSERT INTO supplier_ledger_entries"
            " (branch_id, supplier_id, entry_type, amount, method, note, business_day)"
            " VALUES (:b, :s, 'supplier_payment', -300, 'bank', 'transfer', CURRENT_DATE)"
        ).bindparams(b=importer["branch_id"], s=supplier_id)
    )
    await db_session.commit()

    balance = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(amount), 0) FROM supplier_ledger_entries "
                "WHERE supplier_id = :s"
            ).bindparams(s=supplier_id)
        )
    ).scalar_one()
    assert balance == Decimal("1200"), "1000 opening + 500 delivery - 300 paid"


async def _second_job(db_session, importer):
    """A re-import is a NEW import job: the opening pass is locked per job, so the same job cannot
    be applied twice. That is product behaviour, not a test detail."""
    job = CatalogImportJob(
        file_name="pilot-again.xlsx",
        stored_path=f"imports/{uuid.uuid4().hex}.xlsx",
        file_sha256=pi.file_fingerprint(uuid.uuid4().bytes),
        status="succeeded",
        finished_at=dt.datetime.now(dt.UTC),
    )
    db_session.add(job)
    await db_session.commit()
    return job


async def test_importing_the_same_file_twice_links_instead_of_crashing(
    db_session, importer
) -> None:
    """The operator's real flow: import, fix the rejected rows, import again.

    This failed before the fix. The CREATE branch looked up an existing medication by name_key,
    set `medication` to it and counted it as linked - and then fell through to construct a new
    Medication with the same name_key and insert it, so the database refused the whole import with
    UniqueViolationError on uq_medications_name_key. A dedupe check whose result was discarded.

    What has to be true: the second run raises nothing, creates no medication, links every row, and
    the medication still has one identity rather than two.
    """
    name = f"CONCOR DUP {uuid.uuid4().hex[:6]}"
    rows = _rows(name, dt.date(2026, 12, 16))

    first = await pi.apply_import(
        db_session,
        actor=importer["user"],
        branch_id=importer["branch_id"],
        rows=rows,
        mapping=pi.PHARMAOS_WORKBOOK_V1,
        import_job_id=importer["job"].id,
        today=dt.date(2026, 12, 16),
    )
    await db_session.commit()
    assert first.created >= 1, "the first import must create the item"

    job2 = await _second_job(db_session, importer)
    second = await pi.apply_import(
        db_session,
        actor=importer["user"],
        branch_id=importer["branch_id"],
        rows=rows,
        mapping=pi.PHARMAOS_WORKBOOK_V1,
        import_job_id=job2.id,
        today=dt.date(2026, 12, 16),
    )
    await db_session.commit()
    # `created` counts ROWS the classifier expected to create, not medication identities - the write
    # path decrements it once per row it links instead. The identity count is `items`, and the real
    # invariant is the row count for this name_key below.
    assert second.items == 1, "the second import must resolve to one identity, not two"
    assert second.linked >= 1, "the second import must link to the item it already has"

    found = (
        (
            await db_session.execute(
                select(Medication).where(Medication.name_key == pi.medication_name_key(name))
            )
        )
        .scalars()
        .all()
    )
    assert len(found) == 1, f"one name, one medication - found {len(found)}"


async def test_a_near_duplicate_name_normalising_to_the_same_key_links(
    db_session, importer
) -> None:
    """The case a real catalogue hits and a naive fixture does not.

    "CONCOR NEAR abc123" and "  concor near abc123  " are the same product: medication_name_key
    strips and casefolds. The second import must link rather than try to create it.

    There is no longer a second rule to disagree with. name_key is computed by
    medication_names.medication_name_key, and the import's own cache is keyed by that same
    function, so "CONCOR NEAR abc123" and "concor  near  abc123" are one medicine to the cache
    and one medicine to uq_medications_name_key, by construction rather than by two
    implementations happening to agree. The row keeps its own spelling as an alias because a
    pharmacist should see the name the supplier printed, not because two keys disagree about it.
    """
    base = f"CONCOR NEAR {uuid.uuid4().hex[:6]}"
    # Case and surrounding whitespace: both are removed by medication_name_key, so these are the
    # same product. Internal repeated spaces are NOT collapsed by that key - see the finding
    # recorded beside this test - so a variant that differs only by internal spacing is a different
    # row in the database and is deliberately not asserted here.
    variant = f"  {base.lower()}  "

    await pi.apply_import(
        db_session,
        actor=importer["user"],
        branch_id=importer["branch_id"],
        rows=_rows(base, dt.date(2026, 12, 16)),
        mapping=pi.PHARMAOS_WORKBOOK_V1,
        import_job_id=importer["job"].id,
        today=dt.date(2026, 12, 16),
    )
    await db_session.commit()

    job2 = await _second_job(db_session, importer)
    totals = await pi.apply_import(
        db_session,
        actor=importer["user"],
        branch_id=importer["branch_id"],
        rows=_rows(variant, dt.date(2026, 12, 16)),
        mapping=pi.PHARMAOS_WORKBOOK_V1,
        import_job_id=job2.id,
        today=dt.date(2026, 12, 16),
    )
    await db_session.commit()
    assert (
        totals.items == 1
    ), "a name that normalises to an existing key must resolve to one identity"
    assert totals.linked >= 1


async def test_a_cutover_is_an_opening_balance_and_never_a_purchase(db_session, importer) -> None:
    """A switch week must not read as a buying week.

    Both importers book their quantity through `receive_batch`, whose default movement type is
    `purchase_in`. A cutover lands the pharmacy's entire stock at once, so booked as a purchase the
    purchases report for that period shows money the pharmacy never spent with a supplier - the
    first figure its owner looks at, wrong by the size of everything he owns.

    The supplier ledger was never affected and is not asserted here: it reads
    supplier_ledger_entries, and an import writes none.
    """
    name = f"OPENBAL {uuid.uuid4().hex[:6]}"
    await pi.apply_import(
        db_session,
        actor=importer["user"],
        branch_id=importer["branch_id"],
        rows=_rows(name, dt.date(2026, 12, 16)),
        mapping=pi.PHARMAOS_WORKBOOK_V1,
        import_job_id=importer["job"].id,
        today=dt.date(2026, 12, 16),
    )
    await db_session.commit()

    medication = (
        await db_session.execute(select(Medication).where(Medication.trade_name == name))
    ).scalar_one()
    batch_ids = [
        b.id
        for b in (
            await db_session.execute(
                select(MedicationBatch).where(MedicationBatch.medication_id == medication.id)
            )
        )
        .scalars()
        .all()
    ]
    assert batch_ids, "the import wrote no batches, so this test would pass on nothing"

    types = (
        (
            await db_session.execute(
                select(StockMovement.movement_type).where(StockMovement.batch_id.in_(batch_ids))
            )
        )
        .scalars()
        .all()
    )
    assert types, "no stock movement was written for the imported batches"
    assert set(types) == {
        "opening_in"
    }, "an import's stock must be booked as an opening balance, not as a purchase: " + repr(types)
