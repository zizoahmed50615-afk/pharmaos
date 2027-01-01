"""The cutover import, run end to end against the real database.

The proof this module carries is the loaded state, not the intention: every
assertion below reads back a row the import wrote - a batch in the smallest unit,
a customer's ledger balance, a distributor's outstanding invoice - or the report
line that says why a row was not written.

The file is built by tools/make_cutover_sample.py, the same generator that
produces the sample delivered with this change, so a green run here is a green run
on the artifact and not on a fixture that drifted from it.
"""

import datetime as dt
import importlib.util
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import text

from pharmaos_api.medication_names import medication_name_key
from pharmaos_api.models import User
from pharmaos_api.services import catalog_import_jobs, cutover_import, sales_service
from pharmaos_api.services.cutover_format import (
    SHEET_BALANCES,
    CutoverFormatError,
    read_workbook,
)

SAMPLE_TOOL = Path(__file__).resolve().parents[1] / "tools" / "make_cutover_sample.py"
SWITCH = dt.date(2026, 12, 16)


def _sample_module() -> Any:
    """The delivered generator, loaded by path so the test uses the real tool."""
    spec = importlib.util.spec_from_file_location("make_cutover_sample", SAMPLE_TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _new_branch(session: Any) -> uuid.UUID:
    return (
        await session.execute(
            text(
                "INSERT INTO branches (name, country_code, currency_code)"
                " VALUES (:n, 'EG', 'EGP') RETURNING id"
            ).bindparams(n=f"فرع {uuid.uuid4().hex[:6]}")
        )
    ).scalar_one()


async def _seed_catalogue_item(session: Any, *, trade_name: str, barcode: str) -> uuid.UUID:
    """A catalogue item whose box holds 20, against a file that says 24.

    The packaging chain is what makes the pack level real: level 1 is the box,
    level 3 the tablet, and 20 tablets in the box is the number the file
    disagrees with.
    """
    existing = (
        await session.execute(
            text(
                "SELECT id FROM medications WHERE trade_name = :n AND NOT is_deleted LIMIT 1"
            ).bindparams(n=trade_name)
        )
    ).scalar_one_or_none()
    if existing is not None:
        medication_id = existing
    else:
        medication_id = (
            await session.execute(
                text(
                    "INSERT INTO medications (trade_name, name_key) VALUES (:n, :k) RETURNING id"
                ).bindparams(n=trade_name, k=medication_name_key(trade_name))
            )
        ).scalar_one()
    box_unit = (
        await session.execute(text("SELECT id FROM units WHERE name_en = 'Box' LIMIT 1"))
    ).scalar_one()
    tablet_unit = (
        await session.execute(text("SELECT id FROM units WHERE name_en = 'Tablet' LIMIT 1"))
    ).scalar_one()
    await session.execute(
        text(
            "INSERT INTO medication_packaging"
            " (medication_id, level, unit_id, name_ar, qty_in_parent, selling_price,"
            "  is_sellable, is_default_sale)"
            " VALUES (:m, 1, :box, 'علبة', NULL, 120.00, TRUE, FALSE),"
            "        (:m, 3, :tab, 'قرص', 20, 6.00, TRUE, TRUE)"
            " ON CONFLICT (medication_id, level) DO NOTHING"
        ).bindparams(m=medication_id, box=box_unit, tab=tablet_unit)
    )
    await session.execute(
        text(
            "INSERT INTO medication_barcodes (medication_id, barcode, barcode_type, is_primary)"
            " VALUES (:m, :b, 'EAN13', TRUE) ON CONFLICT (barcode) DO NOTHING"
        ).bindparams(m=medication_id, b=barcode)
    )
    return medication_id


@pytest.fixture
async def cutover(db_session: Any, seeded_user: dict[str, str], tmp_path: Path) -> dict[str, Any]:
    """A branch, a user, the sample workbook, and the catalogue item it collides with."""
    # The one-import-at-a-time rule is real: a job another test left queued would block this import
    # the same way a dead import blocks a pharmacy. The boot path closes those rows, so the fixture
    # does the same instead of assuming a clean table.
    await catalog_import_jobs.mark_interrupted(db_session)
    user = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    branch_id = await _new_branch(db_session)
    await db_session.commit()

    run = uuid.uuid4().hex
    path = _sample_module().build(tmp_path / "pharmacy-export.xlsx", run=run)
    workbook = read_workbook(path)
    linked = next(row for row in workbook.items if row.item_code == "A-1002")
    catalogue_id = await _seed_catalogue_item(
        db_session, trade_name=linked.trade_name, barcode=linked.barcode
    )
    await db_session.commit()
    return {
        "user": user,
        "branch_id": branch_id,
        "path": path,
        "workbook": workbook,
        "catalogue_id": catalogue_id,
        "by_code": {row.item_code: row for row in workbook.items},
    }


async def _run_import(session: Any, env: dict[str, Any], *, dry_run: bool = False) -> Any:
    raw = env["path"].read_bytes()
    workbook = read_workbook(env["path"])
    plan = await cutover_import.plan_cutover(
        session, workbook=workbook, branch_id=env["branch_id"], today=SWITCH
    )
    common = {
        "actor": env["user"],
        "branch_id": env["branch_id"],
        "plan": plan,
        "switch_date": SWITCH,
        "today": SWITCH,
        "file_name": env["path"].name,
        "raw_sha256": cutover_import.file_sha256(raw),
    }
    if dry_run:
        return await cutover_import.apply_cutover(session, dry_run=True, **common)
    job, started = await catalog_import_jobs.start(
        session, actor=env["user"], file_name=env["path"].name, raw=raw
    )
    assert started, "a fresh sample file must not look already imported"
    report = await cutover_import.apply_cutover(session, import_job_id=job.id, **common)
    job.status = catalog_import_jobs.STATUS_SUCCEEDED
    job.stage = catalog_import_jobs.STAGE_DONE
    job.counts = report.as_dict()
    job.finished_at = dt.datetime.now(dt.UTC)
    await session.commit()
    env["job_id"] = job.id
    return report


async def _batch(session: Any, *, trade_name: str, branch_id: Any, batch_number: str) -> Any:
    return (
        await session.execute(
            text(
                "SELECT b.quantity, b.purchase_price, b.expiry_date, b.status"
                " FROM medication_batches b JOIN medications m ON m.id = b.medication_id"
                " WHERE m.trade_name = :n AND b.branch_id = :br AND b.batch_number = :bn"
                " AND NOT b.is_deleted"
            ).bindparams(n=trade_name, br=branch_id, bn=batch_number)
        )
    ).one_or_none()


async def _medication_id(session: Any, trade_name: str) -> Any:
    return (
        await session.execute(
            text("SELECT id FROM medications WHERE trade_name = :n AND NOT is_deleted").bindparams(
                n=trade_name
            )
        )
    ).scalar_one_or_none()


# ---------------------------------------------------------------------------
# The format itself: no database, just the reader.
# ---------------------------------------------------------------------------


def _write_workbook(path: Path, sheets: dict[str, list[list[object]]]) -> Path:
    workbook = Workbook()
    workbook.remove(workbook.active)
    for name, rows in sheets.items():
        sheet = workbook.create_sheet(name)
        for row in rows:
            sheet.append(row)
    workbook.save(str(path))
    return path


def test_a_month_only_expiry_is_the_end_of_that_month(tmp_path: Path) -> None:
    """A box printed "05/2027" is good until the end of May, not the start.

    Resolving it to the 1st would expire the stock a month early and take it off
    the shelf a month before the pharmacy would.
    """
    path = _write_workbook(
        tmp_path / "month-only.xlsx",
        {
            "Items": [
                ["TradeName", "Qty", "CostPrice", "BatchNo", "Expiry"],
                ["Aspirin 20 tab", 1, 10, "AS-1", "05/2027"],
            ]
        },
    )
    workbook = read_workbook(path)
    assert workbook.items[0].expiry == dt.date(2027, 5, 31)


def test_a_missing_items_column_refuses_the_whole_file(tmp_path: Path) -> None:
    """No Qty column is not one bad row: no row could be read at all."""
    path = _write_workbook(
        tmp_path / "no-qty.xlsx",
        {"Items": [["TradeName", "CostPrice"], ["Aspirin 20 tab", 10]]},
    )
    with pytest.raises(CutoverFormatError) as caught:
        read_workbook(path)
    assert caught.value.column == "Qty"


def test_a_workbook_without_an_items_sheet_is_not_this_format(tmp_path: Path) -> None:
    path = _write_workbook(tmp_path / "wrong.xlsx", {"Sheet1": [["hello"]]})
    with pytest.raises(CutoverFormatError):
        read_workbook(path)


def test_column_names_are_matched_through_their_spacing(tmp_path: Path) -> None:
    """The second pharmacy's exporter spells the same column differently."""
    path = _write_workbook(
        tmp_path / "spaced.xlsx",
        {
            "items": [
                ["Item Name", "Quantity", "Cost Price", "Batch No", "Expiry Date"],
                ["Aspirin 20 tab", 2, 10, "AS-1", dt.date(2027, 1, 31)],
            ]
        },
    )
    workbook = read_workbook(path)
    assert workbook.items[0].trade_name == "Aspirin 20 tab"
    assert workbook.items[0].qty_packs == Decimal("2")


# ---------------------------------------------------------------------------
# The rejection path, which the happy path cannot stand in for.
# ---------------------------------------------------------------------------


def test_a_rejected_balance_carries_the_value_the_person_typed(tmp_path: Path) -> None:
    """THE FILE A PHARMACIST MEETS FIRST, when their handover workbook has a typo in it.

    Every other test of this format feeds valid balances, so the happy path was covered three
    ways and the REJECT path by nothing. It crashed: `RejectedRow` is a frozen dataclass with no
    `raw` field, and `_read_balances` passed one, so a workbook with a single unreadable side
    raised TypeError out of `read_workbook` - a stack trace where the person needed the sheet, the
    line and the value they typed. Measured 30 Dec 2026 on 8bd0f30c; mypy was the only instrument
    that saw the two lines.

    What is asserted is what the person needs: the refusal names the sheet and the row Excel
    shows, it says which side was not understood, and it carries the cell's own text so the file
    can be fixed without opening the workbook again.
    """
    # The sample is the real generator's file, so the Items sheet and every required column are
    # whatever the tool produces; the balances sheet is added to it with one side nobody can read.
    path = _sample_module().build(tmp_path / "pharmacy-export.xlsx", run="balances-typo")
    workbook_file = load_workbook(path)
    sheet = workbook_file.create_sheet(SHEET_BALANCES)
    sheet.append(["Side", "Amount"])
    sheet.append(["cashh", "1000.00"])
    workbook_file.save(path)

    workbook = read_workbook(path)

    balances = [row for row in workbook.rejected if row.sheet == SHEET_BALANCES]
    assert len(balances) == 1, [row.as_dict() for row in workbook.rejected]
    row = balances[0]
    assert row.sheet == SHEET_BALANCES
    assert row.row == 2, "row 1 is the header, so the first data row is spreadsheet row 2"
    assert "cashh" in row.reason, row.reason
    assert row.raw == {"Side": "cashh"}, "the report shows what the cell actually held"
    assert row.as_dict()["raw"] == {"Side": "cashh"}, "and the report a screen reads carries it too"


# ---------------------------------------------------------------------------
# The import, against the real database.
# ---------------------------------------------------------------------------


async def test_the_awkward_rows_are_reported_with_their_line_numbers(
    db_session: Any, cutover: dict[str, Any]
) -> None:
    """Four lines the pharmacy has to fix, named by the row Excel shows."""
    report = await _run_import(db_session, cutover)
    rejected = {(row["sheet"], row["row"]): row["reason"] for row in report.rejected}
    # Row 1 is the header, so the fourth data row is spreadsheet row 5.
    assert rejected[("Items", 5)] == "negative_quantity"
    assert rejected[("Items", 6)] == "quantity_unreadable"
    # The sample's last two rows carry a refusal class each: a pack size of zero, and a quantity
    # with no batch number. They were added on 31 Dec 2026 so that every class the importer claims
    # has a row an operator could actually produce.
    assert rejected[("Items", 10)] == "pack_size_invalid"
    assert rejected[("Items", 11)] == "batch_missing"
    assert report.items["rejected"] == 4
    assert report.items["accepted"] == 6
    detail = next(row for row in report.rejected if row["row"] == 6)
    assert detail["detail"] == "12 pcs", "the report shows what the cell actually held"


async def test_a_rejected_line_does_not_stop_the_lines_below_it(
    db_session: Any, cutover: dict[str, Any]
) -> None:
    """The two bad rows sit above a good one; the good one still lands."""
    by_code = cutover["by_code"]
    await _run_import(db_session, cutover)

    concor = by_code["A-1008"]
    batch = await _batch(
        db_session,
        trade_name=concor.trade_name,
        branch_id=cutover["branch_id"],
        batch_number=concor.batch_number,
    )
    assert batch is not None
    assert Decimal(batch[0]) == Decimal("5.000")

    for rejected_row in (5, 6):
        name = next(row.name for row in cutover["workbook"].rejected if row.row == rejected_row)
        assert (
            await _medication_id(db_session, name) is None
        ), f"row {rejected_row} was rejected, so no item may exist for it"


async def test_stock_lands_in_the_items_smallest_unit(
    db_session: Any, cutover: dict[str, Any]
) -> None:
    """A created item has one level - the pack - so its batch counts packs."""
    by_code = cutover["by_code"]
    await _run_import(db_session, cutover)

    augmentin = by_code["A-1001"]
    batch = await _batch(
        db_session,
        trade_name=augmentin.trade_name,
        branch_id=cutover["branch_id"],
        batch_number=augmentin.batch_number,
    )
    assert batch is not None
    assert Decimal(batch[0]) == Decimal("3.000"), "3 boxes, because the box is its unit"
    assert Decimal(batch[1]) == Decimal("84.00"), "cost of one pack, not one tablet"


async def test_a_pack_level_that_disagrees_is_flagged_and_counted_their_way(
    db_session: Any, cutover: dict[str, Any]
) -> None:
    """3 boxes of 24 against a catalogue that says 20 is 72 tablets, not 60.

    The shelf holds what the pharmacy counted; the disagreement is a flag, because
    the same name at a different pack size is either a different pack (the price
    per box is wrong) or a different medicine (the link is wrong).
    """
    by_code = cutover["by_code"]
    report = await _run_import(db_session, cutover)

    assert len(report.pack_mismatches) == 1
    mismatch = report.pack_mismatches[0]
    assert mismatch["row"] == 3
    assert mismatch["catalogue_pack_size"] == "20"
    assert mismatch["file_pack_size"] == "24"
    assert mismatch["units_imported"] == "72.000"
    assert mismatch["units_if_catalogue_pack"] == "60.000"

    panadol = by_code["A-1002"]
    batch = await _batch(
        db_session,
        trade_name=panadol.trade_name,
        branch_id=cutover["branch_id"],
        batch_number=panadol.batch_number,
    )
    assert batch is not None
    assert Decimal(batch[0]) == Decimal("72.000")
    assert Decimal(batch[1]) == Decimal("4.00"), "96 a box of 24 is 4 a tablet"
    assert await _medication_id(db_session, panadol.trade_name) == cutover["catalogue_id"]


async def test_a_product_with_no_barcode_is_imported_without_one(
    db_session: Any, cutover: dict[str, Any]
) -> None:
    """Absence is stored as absence: a placeholder barcode is a scan waiting to
    match the wrong medicine."""
    by_code = cutover["by_code"]
    await _run_import(db_session, cutover)

    saline = by_code["A-1003"]
    medication_id = await _medication_id(db_session, saline.trade_name)
    assert medication_id is not None
    barcodes = (
        await db_session.execute(
            text("SELECT count(*) FROM medication_barcodes WHERE medication_id = :m").bindparams(
                m=medication_id
            )
        )
    ).scalar_one()
    assert barcodes == 0


async def test_an_item_with_nothing_on_the_shelf_is_catalogue_only(
    db_session: Any, cutover: dict[str, Any]
) -> None:
    """Zero on hand is not a lot: no batch, no expiry, no cost to invent."""
    by_code = cutover["by_code"]
    report = await _run_import(db_session, cutover)

    ventolin = by_code["A-1006"]
    medication_id = await _medication_id(db_session, ventolin.trade_name)
    assert (
        medication_id is not None
    ), f"{ventolin.trade_name} was not created; items={report.items}, rejected={report.rejected}"
    batches = (
        await db_session.execute(
            text("SELECT count(*) FROM medication_batches WHERE medication_id = :m").bindparams(
                m=medication_id
            )
        )
    ).scalar_one()
    assert batches == 0


async def test_expired_opening_stock_is_imported_and_counted_as_expired(
    db_session: Any, cutover: dict[str, Any]
) -> None:
    """It is on the shelf, so it lands - and it is counted, because it is money
    the pharmacy is about to write off."""
    by_code = cutover["by_code"]
    report = await _run_import(db_session, cutover)

    amoxil = by_code["A-1007"]
    batch = await _batch(
        db_session,
        trade_name=amoxil.trade_name,
        branch_id=cutover["branch_id"],
        batch_number=amoxil.batch_number,
    )
    assert batch is not None
    assert batch[2] == dt.date(2025, 12, 31)
    assert report.items["expired_rows"] == 1
    assert Decimal(str(report.items["expired_stock_at_cost"])) == Decimal("80.00")


async def test_the_stock_total_is_the_sum_of_the_lots_that_landed(
    db_session: Any, cutover: dict[str, Any]
) -> None:
    """The figure the reconciliation compares against, from the write path."""
    report = await _run_import(db_session, cutover)
    # 3x84 + 72x4 + 12x18.50 + 2x40 + 5x52.50
    assert Decimal(str(report.items["stock_at_cost"])) == Decimal("1104.50")
    assert report.items["stock_lines"] == 5


async def test_a_customer_balance_becomes_one_signed_ledger_entry(
    db_session: Any, cutover: dict[str, Any]
) -> None:
    """The running balance stays SUM(amount) for ever, dated to the switch day."""
    await _run_import(db_session, cutover)
    await _approve_opening(db_session, cutover["branch_id"], "customer")
    balance = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(l.amount), 0), count(*)"
                " FROM customer_ledger_entries l JOIN customers c ON c.id = l.customer_id"
                " JOIN data_subjects s ON s.id = c.subject_id"
                " WHERE s.full_name = :n AND l.branch_id = :br"
                " AND l.entry_type = 'opening_balance'"
            ).bindparams(n="Ahmed Mahmoud", br=cutover["branch_id"])
        )
    ).one()
    assert Decimal(str(balance[0])) == Decimal("1250.00")
    assert balance[1] == 1


async def test_a_supplier_debt_arrives_itemised_by_invoice(
    db_session: Any, cutover: dict[str, Any]
) -> None:
    """One entry per invoice, carrying the distributor's own number, so the debt
    can be paid and disputed invoice by invoice."""
    await _run_import(db_session, cutover)
    await _approve_opening(db_session, cutover["branch_id"], "supplier")
    rows = (
        await db_session.execute(
            text(
                "SELECT l.reference, l.amount FROM supplier_ledger_entries l"
                " JOIN suppliers s ON s.id = l.supplier_id"
                " WHERE s.name = :n AND l.branch_id = :br ORDER BY l.reference"
            ).bindparams(n="Ibn Sina Pharma", br=cutover["branch_id"])
        )
    ).all()
    assert [row[0] for row in rows] == ["INV-88213", "INV-88390"]
    assert [Decimal(str(row[1])) for row in rows] == [Decimal("2500.00"), Decimal("2000.00")]


async def test_a_supplier_with_no_invoice_detail_gets_one_opening_balance(
    db_session: Any, cutover: dict[str, Any]
) -> None:
    await _run_import(db_session, cutover)
    await _approve_opening(db_session, cutover["branch_id"], "supplier")
    row = (
        await db_session.execute(
            text(
                "SELECT l.amount, l.reference, l.note FROM supplier_ledger_entries l"
                " JOIN suppliers s ON s.id = l.supplier_id"
                " WHERE s.name = :n AND l.branch_id = :br"
            ).bindparams(n="Multipharma", br=cutover["branch_id"])
        )
    ).one()
    assert Decimal(str(row[0])) == Decimal("1800.00")
    assert row[1] is None
    assert row[2] == "opening balance 2026-12-16"


async def test_a_distributor_named_only_on_an_invoice_is_still_created(
    db_session: Any, cutover: dict[str, Any]
) -> None:
    """A pharmacy that owes money has that distributor, whether or not the
    suppliers sheet mentions them."""
    await _run_import(db_session, cutover)
    await _approve_opening(db_session, cutover["branch_id"], "supplier")
    row = (
        await db_session.execute(
            text(
                "SELECT s.name, l.amount, l.reference FROM supplier_ledger_entries l"
                " JOIN suppliers s ON s.id = l.supplier_id"
                " WHERE s.name = :n AND l.branch_id = :br"
            ).bindparams(n="Al Dawaa Medical", br=cutover["branch_id"])
        )
    ).one()
    assert row[0] == "Al Dawaa Medical"
    assert Decimal(str(row[1])) == Decimal("620.00")
    assert row[2] == "INV-771"


async def test_a_declared_balance_that_disagrees_with_its_invoices_is_reported(
    db_session: Any, cutover: dict[str, Any]
) -> None:
    """The invoices are posted and the difference is stated, not averaged away."""
    report = await _run_import(db_session, cutover)
    await _approve_opening(db_session, cutover["branch_id"], "supplier")
    assert len(report.suppliers["declared_mismatches"]) == 1
    mismatch = report.suppliers["declared_mismatches"][0]
    assert mismatch["supplier"] == "Pharma Overseas"
    assert Decimal(mismatch["declared"]) == Decimal("900.00")
    assert Decimal(mismatch["invoiced"]) == Decimal("850.00")
    assert Decimal(mismatch["difference"]) == Decimal("50.00")

    posted = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(l.amount), 0) FROM supplier_ledger_entries l"
                " JOIN suppliers s ON s.id = l.supplier_id"
                " WHERE s.name = :n AND l.branch_id = :br"
            ).bindparams(n="Pharma Overseas", br=cutover["branch_id"])
        )
    ).scalar_one()
    assert Decimal(str(posted)) == Decimal("850.00")


async def test_the_opening_snapshot_is_recorded_for_the_sign_off(
    db_session: Any, cutover: dict[str, Any]
) -> None:
    """What the reconciliation screen compares the pharmacy's own figures with."""
    await _run_import(db_session, cutover)
    totals = (
        await db_session.execute(
            text("SELECT import_totals FROM catalog_import_jobs WHERE id = :j").bindparams(
                j=cutover["job_id"]
            )
        )
    ).scalar_one()
    opening = totals["opening_snapshot"]
    assert Decimal(str(opening["stock_at_cost"])) == Decimal("1104.50")
    assert Decimal(str(opening["customer_debt"])) == Decimal("1590.50")
    # 4500 itemised + 1800 + 850 itemised + 620 itemised
    assert Decimal(str(opening["supplier_debt"])) == Decimal("7770.00")
    assert str(opening["branch_id"]) == str(cutover["branch_id"])


async def test_a_dry_run_writes_nothing(db_session: Any, cutover: dict[str, Any]) -> None:
    """The dry run reports the same counts and leaves the shelf untouched."""
    report = await _run_import(db_session, cutover, dry_run=True)
    assert report.dry_run is True
    assert report.items["accepted"] == 6
    assert report.items["would_create"] == 5
    assert report.items["would_link"] == 1

    by_code = cutover["by_code"]
    augmentin = by_code["A-1001"]
    assert await _medication_id(db_session, augmentin.trade_name) is None
    assert (
        await db_session.execute(
            text("SELECT count(*) FROM customer_ledger_entries WHERE branch_id = :b").bindparams(
                b=cutover["branch_id"]
            )
        )
    ).scalar_one() == 0


async def test_the_same_file_twice_is_refused_by_its_fingerprint(
    db_session: Any, cutover: dict[str, Any]
) -> None:
    """The pharmacist presses the button twice; the shelf does not double."""
    await _run_import(db_session, cutover)
    raw = cutover["path"].read_bytes()
    job, started = await catalog_import_jobs.start(
        db_session, actor=cutover["user"], file_name=cutover["path"].name, raw=raw
    )
    assert started is False
    assert job.file_sha256 == cutover_import.file_sha256(raw)


async def test_a_corrected_file_does_not_receive_the_same_lot_twice(
    db_session: Any, cutover: dict[str, Any]
) -> None:
    """The operator fixes the bad line and re-runs. Rows already on the shelf are
    recognised by their lot, and only what is new lands."""
    await _run_import(db_session, cutover)
    before = (
        await db_session.execute(
            text(
                "SELECT batch_number, quantity FROM medication_batches"
                " WHERE branch_id = :b AND NOT is_deleted"
            ).bindparams(b=cutover["branch_id"])
        )
    ).all()
    quantities_before = {row[0]: Decimal(str(row[1])) for row in before}
    assert len(quantities_before) == 5

    from openpyxl import load_workbook

    corrected = cutover["path"].with_name("pharmacy-export-corrected.xlsx")
    workbook = load_workbook(str(cutover["path"]))
    sheet = workbook["Items"]
    # Row 5 (the negative line) is fixed, and one new lot is added.
    for cells in sheet.iter_rows(min_row=2):
        if cells[0].value == "A-1004":
            cells[6].value = 2
    sheet.append(
        [
            "A-1009",
            "Zincovit 30 tab fixed",
            "زنكوفيت",
            "",
            30,
            "tablet",
            4,
            45.00,
            60.00,
            "ZC-10",
            dt.date(2027, 3, 31),
            "C1",
            "Multipharma",
        ]
    )
    workbook.save(str(corrected))

    env = {**cutover, "path": corrected}
    report = await _run_import(db_session, env)
    # THREE ROWS ARE STILL BAD AFTER THIS CORRECTION, and two of them are the sample's own later
    # additions: the "12 pcs" row this file does not touch, and the two rows that carry a refusal
    # class of their own (A-1009 with a pack size of zero, A-1010 with a quantity and no batch). The
    # corrected file fixes A-1004 only, so those three remain.
    assert (
        report.items["rejected"] == 3
    ), "the row this file does not fix and the two class rows remain"
    assert (
        len(report.lot_already_on_shelf) == 5
    ), "the five lots that already landed are recognised, not received again"

    after = (
        await db_session.execute(
            text(
                "SELECT batch_number, quantity FROM medication_batches"
                " WHERE branch_id = :b AND NOT is_deleted"
            ).bindparams(b=cutover["branch_id"])
        )
    ).all()
    quantities_after = {row[0]: Decimal(str(row[1])) for row in after}
    for batch_number, quantity in quantities_before.items():
        assert (
            quantities_after[batch_number] == quantity
        ), f"lot {batch_number} was received a second time"

    # The corrected line is now good and lands with its new lot.
    fixed = next(row for row in read_workbook(corrected).items if row.item_code == "A-1004")
    fixed_batch = await _batch(
        db_session,
        trade_name=fixed.trade_name,
        branch_id=cutover["branch_id"],
        batch_number=fixed.batch_number,
    )
    assert fixed_batch is not None
    assert Decimal(fixed_batch[0]) == Decimal("2.000")


async def _ledger_totals(session: Any, branch_id: Any) -> tuple[Decimal, Decimal]:
    customers = (
        await session.execute(
            text(
                "SELECT COALESCE(SUM(amount), 0) FROM customer_ledger_entries"
                " WHERE branch_id = :b AND NOT is_deleted"
            ).bindparams(b=branch_id)
        )
    ).scalar_one()
    suppliers = (
        await session.execute(
            text(
                "SELECT COALESCE(SUM(amount), 0) FROM supplier_ledger_entries"
                " WHERE branch_id = :b AND NOT is_deleted"
            ).bindparams(b=branch_id)
        )
    ).scalar_one()
    return Decimal(str(customers)), Decimal(str(suppliers))


async def _approve_opening(session, branch_id, side: str):
    """Approve the staged draft, so the ledger assertions below test the posted fact.

    Since 20261218000200 an import stages a DRAFT and posts nothing; the ledger
    only holds what an approver signed. These tests approve first and then assert
    the same ledger facts they always did.
    """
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


async def test_a_corrected_re_upload_does_not_post_the_balances_twice(
    db_session: Any, cutover: dict[str, Any]
) -> None:
    """The expected flow, not an edge case: import, fix the two bad lines, re-upload.

    Without the guard every customer balance and every supplier invoice posts a
    second time, and the pharmacy finds out by reconciling - which is to say too
    late. The lots were already protected by (item, lot, expiry); this is the money
    side of the same run. The corrected rows must still land.
    """
    from openpyxl import load_workbook

    await _run_import(db_session, cutover)
    # The import stages a draft and posts nothing: the ledger is empty until an
    # approver signs, which is the rule this whole change exists to enforce.
    assert await _ledger_totals(db_session, cutover["branch_id"]) == (Decimal("0"), Decimal("0"))
    await _approve_opening(db_session, cutover["branch_id"], "customer")
    await _approve_opening(db_session, cutover["branch_id"], "supplier")
    before = await _ledger_totals(db_session, cutover["branch_id"])
    assert before == (Decimal("1590.50"), Decimal("7770.00"))

    corrected = cutover["path"].with_name("pharmacy-export-fixed.xlsx")
    workbook = load_workbook(str(cutover["path"]))
    for cells in workbook["Items"].iter_rows(min_row=2):
        if cells[0].value == "A-1004":  # the negative line
            cells[6].value = 2
        if cells[0].value == "A-1005":  # the "12 pcs" line
            cells[6].value = 12
    workbook.save(str(corrected))

    report = await _run_import(db_session, {**cutover, "path": corrected})

    # Both quantity rows are fixed here; the two rows that carry their own refusal class - a pack
    # size of zero and a quantity with no batch - are not touched by this correction and stay
    # refused.
    assert report.items["rejected"] == 2, "both bad lines are good; the two class rows remain"
    after = await _ledger_totals(db_session, cutover["branch_id"])
    assert after == before, "the balances were posted once, not twice"
    assert report.customers["skipped_existing_opening_balances"] == 3
    assert report.suppliers["skipped_existing_opening_balances"] == 8
    assert any("would double what customers owe" in note for note in report.notes)

    # ...and the rows the operator fixed are on the shelf.
    for code, expected in (("A-1004", "2.000"), ("A-1005", "12.000")):
        row = next(item for item in read_workbook(corrected).items if item.item_code == code)
        batch = await _batch(
            db_session,
            trade_name=row.trade_name,
            branch_id=cutover["branch_id"],
            batch_number=row.batch_number,
        )
        assert batch is not None, f"{code} was fixed and must now import"
        assert Decimal(batch[0]) == Decimal(expected)


async def test_an_imported_item_can_be_sold_at_the_price_in_the_file(
    db_session: Any, cutover: dict[str, Any]
) -> None:
    """The cutover is finished when the pharmacy can trade, so the proof is a sale.

    A test that asserts the pack row exists proves the data landed. This one rings
    the item up through the ordinary sale path, at the retail price the file gave,
    in the unit the file counted, and then checks the shelf fell by what was sold.
    """
    by_code = cutover["by_code"]
    await _run_import(db_session, cutover)

    augmentin = by_code["A-1001"]
    # A sale belongs to an open drawer (17 Dec).
    from tests.drawer_support import open_drawer

    await open_drawer(db_session, cutover["user"], cutover["branch_id"])
    sale = await sales_service.create_sale(
        db_session,
        branch_id=cutover["branch_id"],
        lines=[sales_service.SaleLine(quantity=Decimal(1), barcode=augmentin.barcode)],
        cashier=cutover["user"],
        payment_method="cash",
        commit=False,
    )
    await db_session.commit()

    assert Decimal(str(sale.total)) == Decimal("96.00"), "the price in the file"
    sold = (
        await db_session.execute(
            text(
                "SELECT i.quantity, i.unit_price FROM invoice_items i WHERE i.invoice_id = :inv"
            ).bindparams(inv=sale.id)
        )
    ).all()
    assert len(sold) == 1
    assert Decimal(str(sold[0][0])) == Decimal("1.000"), "one box, the unit the file counted"
    assert Decimal(str(sold[0][1])) == Decimal("96.00")

    batch = await _batch(
        db_session,
        trade_name=augmentin.trade_name,
        branch_id=cutover["branch_id"],
        batch_number=augmentin.batch_number,
    )
    assert batch is not None
    assert Decimal(batch[0]) == Decimal("2.000"), "3 on the shelf, 1 sold"


async def test_an_item_whose_row_has_no_price_is_reported_as_not_sellable(
    db_session: Any, cutover: dict[str, Any]
) -> None:
    """No price in the file means no pack: catalogued and stocked, not sellable.

    The report counts it rather than inventing a price, because a made-up price is
    money the pharmacy loses one sale at a time.
    """
    report = await _run_import(db_session, cutover)
    assert report.items["created_without_price"] == 1
    ventolin = cutover["by_code"]["A-1006"]
    packs = (
        await db_session.execute(
            text(
                "SELECT count(*) FROM medication_packaging p"
                " JOIN medications m ON m.id = p.medication_id"
                " WHERE m.trade_name = :n AND NOT p.is_deleted"
            ).bindparams(n=ventolin.trade_name)
        )
    ).scalar_one()
    assert packs == 0
