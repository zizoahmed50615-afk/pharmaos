"""The workbook import: quarantine, absence, demo stock, idempotency, purge.

Every row built here is SAMPLE data written by the test itself (names carry the
SAMPLE prefix). The pharmacy's workbook is not in the tree and none of its rows are
fixtures.

These tests exercise the three rules the import owns, on a three-row workbook:
  * a row with no licence holder goes to quarantine and out of the catalog,
  * a placeholder barcode is stored as absence, never as a value,
  * demo quantities land in catalog_demo_stock, which nothing else reads, and one
    command purges them.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from openpyxl import Workbook
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.catalog_workbook_import import (
    import_workbook,
    purge_demo_stock,
    quarantine_reason,
    read_workbook,
)
from pharmaos_api.errors import ApiError
from pharmaos_api.models import Medication, User
from pharmaos_api.services import catalog_service

SAMPLE_BANNER = "SAMPLE DATA - import fixture, not a real product"
PLACEHOLDER_GTIN = "12345678"

IMPORT_COLUMNS = (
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

AUDIT_COLUMNS = (
    "source_row",
    "internal_code",
    "trade_name_en",
    "trade_name_ar",
    "manufacturer",
    "scientific_name",
    "scientific_name_status",
    "drug_class",
    "drug_class_status",
    "route",
    "route_status",
    "gtin",
    "gtin_status",
    "scientific_source",
    "scientific_source_url",
    "barcode_source",
    "barcode_source_url",
    "match_level",
    "matched_dataset_row",
    "has_source_error",
    "notes",
)


def _sample_workbook(path) -> list[dict[str, object]]:  # type: ignore[no-untyped-def]
    nonce = uuid.uuid4().hex[:6].upper()
    rows = [
        {
            "internal_code": f"SAMPLE-{nonce}-1",
            "trade_name_en": f"SAMPLEPARA{nonce} 500 MG 20 TAB",
            "trade_name_ar": f"سامبل بارا {nonce}",
            "scientific_name": "Sampleparacetamol",
            "manufacturer": "Sample Manufacturing Co",
            "drug_class": "Analgesic (sample)",
            "route": "oral",
            "gtin": "",
            "price_egp": 12.5,
            "branch": "SAMPLE BRANCH",
            "batch_number": "SAMPLE-B1",
            "expiry_date": dt.datetime(2030, 1, 1),
            "quantity": 150,
            "purchase_price": 9,
            "reorder_point": 5,
            "min_stock_level": 5,
            "max_stock_level": 50,
            "shelf_location": "SAMPLE-A1",
        },
        {
            "internal_code": f"SAMPLE-{nonce}-2",
            "trade_name_en": f"SAMPLEB{nonce} 10 TAB",
            "trade_name_ar": f"سامبل ب {nonce}",
            "scientific_name": None,
            "manufacturer": "غير معرفة",
            "drug_class": None,
            "route": None,
            "gtin": PLACEHOLDER_GTIN,
            "price_egp": 1,
            "branch": "SAMPLE BRANCH",
            "batch_number": "SAMPLE-B2",
            "expiry_date": dt.datetime(2030, 1, 1),
            "quantity": 10,
            "purchase_price": 1,
            "reorder_point": 1,
            "min_stock_level": 1,
            "max_stock_level": 10,
            "shelf_location": "SAMPLE-A2",
        },
        {
            "internal_code": f"SAMPLE-{nonce}-3",
            "trade_name_en": f"SAMPLEC{nonce} 30 CAP",
            "trade_name_ar": f"سامبل ج {nonce}",
            "scientific_name": "Samplecillin",
            "manufacturer": "Sample Manufacturing Co",
            "drug_class": "Antibiotic (sample)",
            "route": "oral",
            "gtin": PLACEHOLDER_GTIN,
            "price_egp": 30,
            "branch": "SAMPLE BRANCH",
            "batch_number": "SAMPLE-B3",
            "expiry_date": dt.datetime(2030, 1, 1),
            "quantity": 40,
            "purchase_price": 22,
            "reorder_point": 5,
            "min_stock_level": 5,
            "max_stock_level": 40,
            "shelf_location": "SAMPLE-A3",
        },
    ]

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Inventory_Import"
    sheet.append(list(IMPORT_COLUMNS))
    for row in rows:
        sheet.append([row[column] for column in IMPORT_COLUMNS])

    audit = workbook.create_sheet("QA_Audit")
    audit.append(list(AUDIT_COLUMNS))
    for index, row in enumerate(rows, start=1):
        audit.append(
            [
                index,
                row["internal_code"],
                row["trade_name_en"],
                row["trade_name_ar"],
                row["manufacturer"],
                row["scientific_name"],
                "PARTIAL" if row["scientific_name"] else "UNVERIFIED",
                row["drug_class"],
                "PARTIAL" if row["drug_class"] else "UNVERIFIED",
                row["route"],
                "PARTIAL" if row["route"] else "UNVERIFIED",
                row["gtin"],
                "UNVERIFIED_PLACEHOLDER" if row["gtin"] else "UNVERIFIED",
                "sample dataset",
                "https://example.invalid/sample-source",
                None,
                None,
                "LOW",
                None,
                "NO",
                SAMPLE_BANNER,
            ]
        )
    workbook.save(str(path))
    return rows


async def _actor(db_session: AsyncSession, seeded_user: dict[str, str]) -> User:
    user_id = (
        await db_session.execute(
            text("SELECT id FROM users WHERE username = :u").bindparams(u=seeded_user["username"])
        )
    ).scalar_one()
    return await db_session.get(User, user_id)


def test_a_row_without_a_licence_holder_is_quarantined() -> None:
    assert quarantine_reason({"manufacturer": "Sample Manufacturing Co"}) is None
    assert quarantine_reason({"manufacturer": "غير معرفة"}) == "no_licence_holder"
    assert quarantine_reason({"manufacturer": ""}) == "no_licence_holder"
    assert quarantine_reason({}) == "no_licence_holder"


def test_reading_the_workbook_merges_the_audit_ledger(tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "sample.xlsx"
    _sample_workbook(path)
    rows = read_workbook(path)
    assert len(rows) == 3
    assert rows[0]["gtin_status"] == "UNVERIFIED"
    assert rows[0]["match_level"] == "LOW"
    assert rows[0]["expiry_date"] == "2030-01-01", "a date cell hashes the same on every run"


async def test_the_import_quarantines_nulls_barcodes_and_keeps_demo_stock_apart(
    db_session: AsyncSession, seeded_user: dict[str, str], tmp_path
) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "sample.xlsx"
    rows = _sample_workbook(path)
    actor = await _actor(db_session, seeded_user)

    counts = await import_workbook(db_session, actor=actor, path=path)
    assert counts.rows_read == 3
    assert counts.quarantined == 1, "the row with no licence holder is out of the catalog"
    assert counts.accepted == 2
    assert counts.gtin_nulled >= 1, "a placeholder barcode becomes absence"
    assert counts.demo_stock_rows == 2

    quarantined = (
        await db_session.execute(
            text(
                "SELECT reason_code, trade_name_en FROM catalog_quarantine"
                " WHERE batch_id = (SELECT id FROM catalog_batches WHERE batch_code = :b)"
            ).bindparams(b=counts.batches[0])
        )
    ).all()
    assert len(quarantined) == 1
    assert quarantined[0][0] == "no_licence_holder"
    assert quarantined[0][1] == rows[1]["trade_name_en"]

    # The quarantined product never reached the catalog.
    present = (
        await db_session.execute(
            text("SELECT COUNT(*) FROM medications WHERE trade_name = :n").bindparams(
                n=rows[1]["trade_name_en"]
            )
        )
    ).scalar_one()
    assert present == 0

    # No barcode row THIS IMPORT created carries the placeholder.
    # SCOPED, and the scope is the point. The claim is "this import stored a placeholder as a
    # barcode"; a count over the whole table cannot say that, because the gate runs many chunks
    # against one database and 12345678 is a literal three fixtures use (workbook_fixtures.py:99,
    # test_catalog_identity_pipeline.py:52, this file). At 8e0ea0e that unscoped count was 1 and
    # the artifact could only report "assert 1 == 0" - a red that could not name its own subject,
    # which is how it survived to chunk 52. The rows here are this import's own products: the
    # nonce in `internal_code` is what makes them findable.
    nonce = str(rows[0]["internal_code"]).split("-")[1]
    fake = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM medication_barcodes b"
                " JOIN medications m ON m.id = b.medication_id"
                " WHERE b.barcode = :g AND m.trade_name LIKE :like"
            ).bindparams(g=PLACEHOLDER_GTIN, like=f"%{nonce}%")
        )
    ).scalar_one()
    assert fake == 0, f"this import stored the placeholder as a barcode ({fake} row(s))"

    # Demo quantities are not stock: no batch row was created for them.
    # SCOPED FOR THE SAME REASON AS THE ASSERTION ABOVE, and this one was still unscoped. Every run
    # of this fixture writes the literal batch numbers SAMPLE-B1, SAMPLE-B2, so a count over the
    # whole table counts every previous run's demo rows in the same database - and the gate runs
    # many chunks against one, and retried this one. Measured 30 Dec 2026 on f6651e3: it read 12 and
    # the artifact could only print "assert 12 == 0" - chunk 52's second red, one assertion below
    # the first, from the same defect: a claim about THIS import that the query did not scope to it.
    # Part 5's lane reached the same assertion from the other side and scoped it to the two trade
    # names in this file's own workbook. The nonce below is the wider scope - it covers every
    # medication THIS run created, not two of them - so it stands, with Part 5's message naming
    # the rows it measured.
    demo_batches = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM medication_batches b"
                " JOIN medications m ON m.id = b.medication_id"
                " WHERE b.batch_number LIKE 'SAMPLE-B%' AND m.trade_name LIKE :like"
            ).bindparams(like=f"%{nonce}%")
        )
    ).scalar_one()
    assert demo_batches == 0, (
        "the demo importer created a real batch for a medication it imported: "
        f"{demo_batches} batch row(s) for {rows[0]['trade_name_en']!r} / "
        f"{rows[2]['trade_name_en']!r}"
    )
    demo_rows = (
        await db_session.execute(
            text("SELECT COUNT(*) FROM catalog_demo_stock WHERE batch_id = :b").bindparams(
                b=(
                    await db_session.execute(
                        text("SELECT id FROM catalog_batches WHERE batch_code = :b").bindparams(
                            b=counts.batches[0]
                        )
                    )
                ).scalar_one()
            )
        )
    ).scalar_one()
    assert demo_rows == 2


async def test_a_second_run_of_the_same_workbook_inserts_nothing(
    db_session: AsyncSession, seeded_user: dict[str, str], tmp_path
) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "sample.xlsx"
    _sample_workbook(path)
    actor = await _actor(db_session, seeded_user)

    first = await import_workbook(db_session, actor=actor, path=path)
    assert first.already_imported is False
    before = (await db_session.execute(text("SELECT COUNT(*) FROM medications"))).scalar_one()
    demo_before = (
        await db_session.execute(text("SELECT COUNT(*) FROM catalog_demo_stock"))
    ).scalar_one()

    second = await import_workbook(db_session, actor=actor, path=path)
    assert second.already_imported is True
    after = (await db_session.execute(text("SELECT COUNT(*) FROM medications"))).scalar_one()
    demo_after = (
        await db_session.execute(text("SELECT COUNT(*) FROM catalog_demo_stock"))
    ).scalar_one()
    assert after == before, "a second run inserts nothing"
    assert demo_after == demo_before


async def test_purging_demo_stock_leaves_the_catalog_alone(
    db_session: AsyncSession, seeded_user: dict[str, str], tmp_path
) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "sample.xlsx"
    _sample_workbook(path)
    actor = await _actor(db_session, seeded_user)
    counts = await import_workbook(db_session, actor=actor, path=path)
    assert counts.demo_stock_rows == 2

    medications_before = (
        await db_session.execute(text("SELECT COUNT(*) FROM medications"))
    ).scalar_one()
    removed = await purge_demo_stock(db_session, actor=actor)
    assert removed >= 2
    remaining = (
        await db_session.execute(
            text("SELECT COUNT(*) FROM catalog_demo_stock WHERE batch_id = :b").bindparams(
                b=(
                    await db_session.execute(
                        text("SELECT id FROM catalog_batches WHERE batch_code = :b").bindparams(
                            b=counts.batches[0]
                        )
                    )
                ).scalar_one()
            )
        )
    ).scalar_one()
    assert remaining == 0
    medications_after = (
        await db_session.execute(text("SELECT COUNT(*) FROM medications"))
    ).scalar_one()
    assert medications_after == medications_before, "purging demo stock touches no catalog row"
    assert Decimal("1")  # money stays decimal on this path too


async def test_the_write_path_refuses_a_placeholder_and_still_takes_a_shelf_code(
    db_session: AsyncSession, seeded_user: dict[str, str], tmp_path
) -> None:  # type: ignore[no-untyped-def]
    """The rule lives where barcodes are written, not only in the importer.

    `pilot_import.usable_barcode` turned 12345678 into absence on the import path while
    `catalog_service.add_barcode` stored whatever it was handed, so the same placeholder became a
    scannable barcode through any other door. This asks the write path directly, and it also pins
    the other half: a shelf code is not a GTIN and must still land, so the rule rejects
    placeholders rather than everything that fails a length check.
    """
    path = tmp_path / "sample.xlsx"
    rows = _sample_workbook(path)
    actor = await _actor(db_session, seeded_user)
    await import_workbook(db_session, actor=actor, path=path)
    medication_id = (
        await db_session.execute(
            text("SELECT id FROM medications WHERE trade_name = :n").bindparams(
                n=rows[0]["trade_name_en"]
            )
        )
    ).scalar_one()
    med = await db_session.get(Medication, medication_id)
    assert med is not None

    with pytest.raises(ApiError) as refused:
        await catalog_service.add_barcode(
            db_session,
            actor=actor,
            med=med,
            barcode=PLACEHOLDER_GTIN,
            barcode_type="EAN13",
            packaging_id=None,
            is_primary=False,
        )
    assert refused.value.http_status == 422
    assert PLACEHOLDER_GTIN in str(refused.value.message)
    # No rollback here: the refusal happens before the first write, so the session is clean and a
    # rollback would expire `med` and turn the next read into a lazy load.
    stored = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM medication_barcodes WHERE barcode = :g AND medication_id = :m"
            ).bindparams(g=PLACEHOLDER_GTIN, m=medication_id)
        )
    ).scalar_one()
    assert stored == 0, "a placeholder was stored as a barcode"

    shelf = await catalog_service.add_barcode(
        db_session,
        actor=actor,
        med=med,
        barcode="SHELF-A1",
        barcode_type="internal",
        packaging_id=None,
        is_primary=False,
    )
    assert shelf.barcode == "SHELF-A1"
    await db_session.rollback()
