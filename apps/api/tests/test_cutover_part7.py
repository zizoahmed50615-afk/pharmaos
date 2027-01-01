"""Part 7 of the ERP plan: the cutover, proved task by task.

Each test names the plan row it closes, and each one asserts on the loaded state or
on a line of the report - never on an intention:

  7.3  every rejected row is named by its Excel row, with what was wrong in it
  7.4  reconciliation is at the BATCH level: count, expiry, cost - and it is read
       back from the shelf, not recomputed from the file it came from
  7.5  a new exporter is added by a MAP, not by code
  7.6  prior periods land as opening balances; a cutover creates no sale
  7.7  a lot that arrived from the old system can be returned to its distributor

The file is the delivered generator (tools/make_cutover_sample.py), so a green run
here is a green run on the artifact.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import text

from pharmaos_api.models import User
from pharmaos_api.services import (
    catalog_import_jobs,
    cutover_format,
    cutover_import,
    cutover_maps,
    purchase_return_service,
)
from pharmaos_api.services.cutover_format import CutoverFormatError, read_workbook

SAMPLE_TOOL = Path(__file__).resolve().parents[1] / "tools" / "make_cutover_sample.py"
SWITCH = dt.date(2026, 12, 16)

#: The two rows the sample generator makes unreadable on purpose: a negative count
#: (the old system's book is wrong) and a quantity cell holding "12 pcs".
NEGATIVE_ROW = 5
UNREADABLE_QTY_ROW = 6


def _sample_module() -> Any:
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


@pytest.fixture
async def exported(db_session: Any, seeded_user: dict[str, str], tmp_path: Path) -> dict[str, Any]:
    """A branch, a user, and the sample workbook, ready to import."""
    await catalog_import_jobs.mark_interrupted(db_session)
    user = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    branch_id = await _new_branch(db_session)
    await db_session.commit()
    path = _sample_module().build(tmp_path / "pharmacy-export.xlsx", run=uuid.uuid4().hex)
    return {"user": user, "branch_id": branch_id, "path": path}


async def _import(session: Any, env: dict[str, Any], *, dry_run: bool = False) -> Any:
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
    assert started
    report = await cutover_import.apply_cutover(session, import_job_id=job.id, **common)
    job.status = catalog_import_jobs.STATUS_SUCCEEDED
    job.stage = catalog_import_jobs.STAGE_DONE
    job.counts = report.as_dict()
    job.finished_at = dt.datetime.now(dt.UTC)
    await session.commit()
    return report


# ---------------------------------------------------------------------------
# 7.3 - every rejected row is justified by its Excel row
# ---------------------------------------------------------------------------


async def test_every_rejection_names_its_excel_row_and_the_cell_that_failed(
    db_session: Any, exported: dict[str, Any]
) -> None:
    """A rejection that says "3 rows failed" is not this: the pharmacist fixes their
    own spreadsheet, so the row number has to be the one Excel prints - and the
    reason has to say what the cell held, or they cannot tell which of two numbers
    on the line is wrong."""
    report = await _import(db_session, exported)

    rejected = {(row["sheet"], row["row"]): row for row in report.rejected}
    assert ("Items", NEGATIVE_ROW) in rejected
    assert ("Items", UNREADABLE_QTY_ROW) in rejected
    assert rejected[("Items", NEGATIVE_ROW)]["reason"] == "negative_quantity"
    assert rejected[("Items", UNREADABLE_QTY_ROW)]["reason"] == "quantity_unreadable"
    # The offending cell travels with the rejection: "12 pcs" is what a person can
    # find with Ctrl-F in their own file, and "unreadable" alone is not.
    assert rejected[("Items", UNREADABLE_QTY_ROW)]["detail"] == "12 pcs"
    assert rejected[("Items", NEGATIVE_ROW)]["detail"] == "-2"

    # The row numbers are the workbook's, not an index into the accepted rows: read
    # the file back and check the cell at that line really holds the bad value.
    sheet = load_workbook(str(exported["path"]), read_only=True, data_only=True)["Items"]
    rows = list(sheet.iter_rows(values_only=True))
    assert rows[NEGATIVE_ROW - 1][6] == -2
    assert rows[UNREADABLE_QTY_ROW - 1][6] == "12 pcs"

    # Every rejection in the report, on every sheet, carries a sheet, a row and a
    # reason. A rejection with no line number is a message nobody can act on.
    for row in report.rejected:
        assert row["sheet"] and isinstance(row["row"], int) and row["reason"]


# ---------------------------------------------------------------------------
# 7.4 - reconciliation at the batch level: count, expiry, cost
# ---------------------------------------------------------------------------


async def test_the_report_reconciles_every_lot_it_wrote_against_the_shelf(
    db_session: Any, exported: dict[str, Any]
) -> None:
    """Batch by batch, not item by item: three lots of one medicine at the wrong
    expiries, or one lot at double the cost and another at half, sum to the right
    quantity and the right money while the shelf is wrong."""
    report = await _import(db_session, exported)
    reconciliation = report.reconciliation

    assert reconciliation["mode"] == "written"
    assert reconciliation["batches"]["file"] == reconciliation["batches"]["shelf"]
    assert reconciliation["quantity"]["file"] == reconciliation["quantity"]["shelf"]
    assert reconciliation["cost"]["file"] == reconciliation["cost"]["shelf"]
    assert reconciliation["difference"] == "0.00"
    assert reconciliation["mismatched"] == []
    assert reconciliation["missing_from_shelf"] == []
    assert reconciliation["matched"] == reconciliation["batches"]["file"] > 0

    # The expiry months are part of the reconciliation, not a footnote: a shelf
    # whose total is right and whose expiries are shifted is the same money in the
    # wrong month, and that is what FEFO sells first.
    buckets = reconciliation["expiry_buckets"]
    assert buckets, "the reconciliation must say what expiries it landed"
    assert all(entry["file"] == entry["shelf"] for entry in buckets.values())

    # And the report is not believed on its own word: the shelf total is read from
    # the database in this test and must equal what the report claims.
    shelf = (
        await db_session.execute(
            text(
                "SELECT count(*), COALESCE(SUM(b.quantity), 0),"
                "       COALESCE(SUM(b.quantity * b.purchase_price), 0)"
                " FROM medication_batches b"
                " WHERE b.branch_id = :br AND NOT b.is_deleted"
            ).bindparams(br=exported["branch_id"])
        )
    ).one()
    assert int(shelf[0]) == reconciliation["batches"]["shelf"]
    assert Decimal(str(shelf[1])) == Decimal(reconciliation["quantity"]["shelf"])
    assert Decimal(str(shelf[2])).quantize(Decimal("0.01")) == Decimal(
        reconciliation["cost"]["shelf"]
    )


async def test_a_lot_at_the_wrong_cost_is_named_by_its_row(
    db_session: Any, exported: dict[str, Any]
) -> None:
    """The reconciliation has to be able to fail, or it is a sentence and not a check."""
    plan = await cutover_import.plan_cutover(
        db_session,
        workbook=read_workbook(exported["path"]),
        branch_id=exported["branch_id"],
        today=SWITCH,
    )
    report = await _import(db_session, exported)
    assert report.reconciliation["mismatched"] == []
    assert report.reconciliation["matched"] > 0
    # The lot to disturb is one the run itself read back from the shelf, so the
    # test cannot fail because the file's first row was skipped for a reason that
    # has nothing to do with reconciliation.
    target = report.reconciliation["matched_sample"][0]

    # The shelf now holds this lot at a different cost, as a bad correction would.
    updated = await db_session.execute(
        text(
            "UPDATE medication_batches SET purchase_price = purchase_price + 1"
            " WHERE branch_id = :br AND batch_number = :bn AND expiry_date = :e"
            "   AND NOT is_deleted"
        ).bindparams(
            br=exported["branch_id"],
            bn=target["batch_number"],
            e=dt.date.fromisoformat(target["expiry"]),
        )
    )
    assert updated.rowcount == 1, (
        f"the lot the run read back is not on the shelf: {target['trade_name']!r}"
        f" {target['batch_number']} exp {target['expiry']}"
    )
    await db_session.flush()

    reconciliation = await cutover_import.reconcile_batches(
        db_session, plan=plan, branch_id=exported["branch_id"]
    )
    assert len(reconciliation["mismatched"]) == 1
    mismatch = reconciliation["mismatched"][0]
    assert mismatch["row"] == target["row"]
    assert mismatch["batch_number"] == target["batch_number"]
    assert "unit_cost" in mismatch["difference"]
    assert mismatch["shelf_unit_cost"] != mismatch["file_unit_cost"]
    assert reconciliation["difference"] != "0.00"


async def test_a_lot_that_did_not_land_is_named_by_its_row(
    db_session: Any, exported: dict[str, Any]
) -> None:
    """A batch the report cannot find on the shelf is the worst outcome of a
    cutover, and it must be a named row rather than a smaller total."""
    plan = await cutover_import.plan_cutover(
        db_session,
        workbook=read_workbook(exported["path"]),
        branch_id=exported["branch_id"],
        today=SWITCH,
    )
    report = await _import(db_session, exported)
    assert report.reconciliation["matched"] > 0
    target = report.reconciliation["matched_sample"][0]

    await db_session.execute(
        text(
            "UPDATE medication_batches SET is_deleted = TRUE"
            " WHERE branch_id = :br AND batch_number = :bn AND expiry_date = :e"
            "   AND NOT is_deleted"
        ).bindparams(
            br=exported["branch_id"],
            bn=target["batch_number"],
            e=dt.date.fromisoformat(target["expiry"]),
        )
    )
    await db_session.flush()

    reconciliation = await cutover_import.reconcile_batches(
        db_session, plan=plan, branch_id=exported["branch_id"]
    )
    missing = reconciliation["missing_from_shelf"]
    assert [entry["row"] for entry in missing] == [target["row"]]
    assert missing[0]["batch_number"] == target["batch_number"]
    assert missing[0]["reason"]


async def test_a_dry_run_reconciles_from_the_file_and_says_it_did(
    db_session: Any, exported: dict[str, Any]
) -> None:
    """The dry run writes nothing, so it cannot compare against a shelf. It still
    says how many lots and which expiries it would land, and it says plainly that
    the shelf side is unmeasured rather than printing a zero that looks like a
    match."""
    report = await _import(db_session, exported, dry_run=True)
    reconciliation = report.reconciliation
    assert reconciliation["mode"] == "dry_run"
    assert reconciliation["batches"]["file"] > 0
    assert reconciliation["batches"]["shelf"] == 0
    assert reconciliation["quantity"]["shelf"] == "0"
    assert "nothing was written" in str(reconciliation["note"]).lower()
    bucket_total = sum(entry for entry in reconciliation["expiry_buckets"].values())
    assert bucket_total == reconciliation["batches"]["file"]

    count = (
        await db_session.execute(
            text("SELECT count(*) FROM medication_batches WHERE branch_id = :br").bindparams(
                br=exported["branch_id"]
            )
        )
    ).scalar_one()
    assert count == 0


# ---------------------------------------------------------------------------
# 7.6 - prior periods are opening balances, never invented sales
# ---------------------------------------------------------------------------


async def test_a_cutover_creates_no_sale_and_lands_prior_periods_as_balances(
    db_session: Any, exported: dict[str, Any]
) -> None:
    """The old system keeps its sales history; the pharmacy enters PharmaOS with
    totals in hand. An invented sale would be a number no paper supports, and the
    report says how it knows: the invoice count before and after the run."""
    report = await _import(db_session, exported)

    assert report.history["invoices_created_by_this_run"] == 0
    assert report.history["opening_balances_only"] is True
    invoices = (
        await db_session.execute(
            text("SELECT count(*) FROM invoices WHERE branch_id = :br").bindparams(
                br=exported["branch_id"]
            )
        )
    ).scalar_one()
    assert invoices == 0

    # The money side is a draft opening balance dated to the switch day, with the
    # pharmacy's own totals in it - the figure the sign-off compares.
    openings = (
        (
            await db_session.execute(
                text(
                    "SELECT side, status, switch_date, total_amount FROM opening_balances"
                    " WHERE branch_id = :br ORDER BY side"
                ).bindparams(br=exported["branch_id"])
            )
        )
        .mappings()
        .all()
    )
    assert openings, "the customer and supplier sides must both be staged"
    customer = next(row for row in openings if row["side"] == "customer")
    assert customer["status"] == "draft"
    assert customer["switch_date"] == SWITCH
    assert Decimal(str(customer["total_amount"])) == Decimal(str(report.customers["balance_total"]))

    # Nothing of a draft reaches the ledger: a balance nobody approved is not a
    # balance the reports may read.
    ledger = (
        await db_session.execute(
            text(
                "SELECT count(*) FROM customer_ledger_entries"
                " WHERE branch_id = :br AND entry_type = 'opening_balance'"
            ).bindparams(br=exported["branch_id"])
        )
    ).scalar_one()
    assert ledger == 0

    # The distributor's invoices keep the old system's numbers, one line each, so
    # the pharmacy pays and disputes them one at a time rather than as one lump.
    supplier_side = next(row for row in openings if row["side"] == "supplier")
    lines = (
        await db_session.execute(
            text(
                "SELECT lines FROM opening_balances WHERE branch_id = :br AND side = 'supplier'"
            ).bindparams(br=exported["branch_id"])
        )
    ).scalar_one()
    references = {str(line.get("reference")) for line in lines}
    assert {"INV-88213", "INV-88390"} <= references
    # The draft's total is everything the pharmacy owes: the invoices line by line
    # plus the distributors whose file carried only a balance.
    assert Decimal(str(supplier_side["total_amount"])) == Decimal(
        str(report.suppliers["balance_total"])
    )
    assert Decimal(str(supplier_side["total_amount"])) >= Decimal(
        str(report.invoices["outstanding_total"])
    )


# ---------------------------------------------------------------------------
# 7.7 - a purchase from before the switch can be returned
# ---------------------------------------------------------------------------


async def test_a_lot_from_the_old_system_can_be_returned_to_its_distributor(
    db_session: Any, exported: dict[str, Any]
) -> None:
    """The first weeks after a switch are when expired stock goes back. A return
    needs the lot to name its distributor - purchase_return_service refuses one
    that does not, rightly, because a return moves money against a named party -
    and it needs the old invoice number to stay on the credit note."""
    await _import(db_session, exported)

    lots = (
        (
            await db_session.execute(
                text(
                    "SELECT b.id, b.quantity, b.purchase_price, b.supplier_id, s.name AS supplier"
                    " FROM medication_batches b"
                    " JOIN suppliers s ON s.id = b.supplier_id"
                    " WHERE b.branch_id = :br AND b.quantity > 0 AND NOT b.is_deleted"
                    " ORDER BY b.batch_number"
                ).bindparams(br=exported["branch_id"])
            )
        )
        .mappings()
        .all()
    )
    assert lots, "every imported lot must name the distributor that supplied it"
    lot = lots[0]
    assert lot["supplier"] in {
        "Ibn Sina Pharma",
        "Multipharma",
        "Pharma Overseas",
    }, "the lot names a distributor from the file, not a made-up one"

    payable_before = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(amount), 0) FROM supplier_ledger_entries"
                " WHERE supplier_id = :s AND NOT is_deleted"
            ).bindparams(s=lot["supplier_id"])
        )
    ).scalar_one()

    legacy_invoice = "INV-88213"
    draft = await purchase_return_service.create_draft(
        db_session,
        actor=exported["user"],
        branch_id=exported["branch_id"],
        supplier_id=lot["supplier_id"],
        lines=[
            purchase_return_service.PurchaseReturnLine(
                batch_id=lot["id"], quantity=Decimal("1.000"), reason="expired on the shelf"
            )
        ],
        return_date=SWITCH + dt.timedelta(days=20),
        reason=f"return of a purchase made before the switch, old invoice {legacy_invoice}",
        commit=False,
    )
    posted = await purchase_return_service.post(
        db_session, actor=exported["user"], return_id=uuid.UUID(str(draft["id"])), commit=False
    )
    await db_session.flush()

    # The credit note carries the old system's invoice number, so the distributor
    # can match it against their own book.
    assert legacy_invoice in str(posted.get("reason") or "")

    # The money moved against the right party, and only by what went back.
    payable_after = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(amount), 0) FROM supplier_ledger_entries"
                " WHERE supplier_id = :s AND NOT is_deleted"
            ).bindparams(s=lot["supplier_id"])
        )
    ).scalar_one()
    reduction = Decimal(str(payable_before)) - Decimal(str(payable_after))
    assert reduction == Decimal(str(posted["total_amount"])) > 0

    # And the units left the lot.
    remaining = (
        await db_session.execute(
            text("SELECT quantity FROM medication_batches WHERE id = :b").bindparams(b=lot["id"])
        )
    ).scalar_one()
    assert Decimal(str(remaining)) == Decimal(str(lot["quantity"])) - Decimal("1.000")


# ---------------------------------------------------------------------------
# 7.5 - a new exporter is added by a map, not by code
# ---------------------------------------------------------------------------

#: A second exporter's vocabulary: none of these headers is an alias the built-in
#: map knows, which is the point - this is a system the tree has never seen.
OTHER_SYSTEM_HEADERS = [
    "Medicine",
    "Balance Qty",
    "Unit Cost",
    "Lot #",
    "Valid Until",
    "Shelf Code",
    "Distributor",
    "Pack Of",
]

OTHER_SYSTEM_MAP = {
    "slug": "other-pharmacy-9",
    "name": "Another Egyptian pharmacy system, 9.x",
    "sheets": {
        "Items": {
            "names": ["Stock"],
            "columns": {
                "TradeName": ["Medicine"],
                "Qty": ["Balance Qty"],
                "CostPrice": ["Unit Cost"],
                "BatchNo": ["Lot #"],
                "Expiry": ["Valid Until"],
                "Shelf": ["Shelf Code"],
                "Supplier": ["Distributor"],
                "PackSize": ["Pack Of"],
            },
        }
    },
    "date_formats": ["%d.%m.%Y"],
}


def _write_other_system_file(path: Path) -> Path:
    workbook = Workbook()
    workbook.remove(workbook.active)
    sheet = workbook.create_sheet("Stock")
    sheet.append(OTHER_SYSTEM_HEADERS)
    sheet.append(["Aspirin 30 tab", 4, 11.50, "AS-9", "14.03.2027", "B2", "Al Dawaa", 30])
    workbook.save(str(path))
    return path


def test_a_new_exporter_is_read_by_a_map_with_no_code_change(tmp_path: Path) -> None:
    """The file has no Items sheet and not one column the built-in map knows. With
    its map it reads; without one it is refused and says what it wanted. That is
    what "added by a map" means: a JSON file, reviewed, not a release."""
    path = _write_other_system_file(tmp_path / "other-system.xlsx")

    with pytest.raises(CutoverFormatError):
        read_workbook(path)

    mapping = cutover_maps.map_from_dict(OTHER_SYSTEM_MAP, origin="test")
    workbook = read_workbook(path, mapping)

    assert workbook.map_slug == "other-pharmacy-9"
    assert workbook.sheet_rows["Items"] == 1
    row = workbook.items[0]
    assert row.trade_name == "Aspirin 30 tab"
    assert row.qty_packs == Decimal("4")
    assert row.cost_per_pack == Decimal("11.5")
    assert row.batch_number == "AS-9"
    assert row.expiry == dt.date(2027, 3, 14)
    assert row.supplier == "Al Dawaa"
    assert row.pack_size == Decimal("30")


def test_a_saved_map_is_reused_by_its_slug(tmp_path: Path) -> None:
    """The second pharmacy on the same system passes a slug, not a path: the map is
    saved beside the pharmacy's data, so it survives an app reinstall."""
    mapping = cutover_maps.map_from_dict(OTHER_SYSTEM_MAP, origin="test")
    saved = cutover_maps.save_map(mapping, data_dir=tmp_path)
    assert saved.is_file()
    assert json.loads(saved.read_text(encoding="utf-8"))["slug"] == "other-pharmacy-9"

    loaded = cutover_maps.load_map("other-pharmacy-9", data_dir=tmp_path)
    assert loaded.slug == mapping.slug
    assert loaded.sheet(cutover_maps.SHEET_ITEMS).columns["TradeName"] == ("Medicine",)
    assert "other-pharmacy-9" in [
        slug for slug, _name, _origin in cutover_maps.available_maps(data_dir=tmp_path)
    ]


def test_an_unknown_map_name_lists_the_maps_that_exist(tmp_path: Path) -> None:
    with pytest.raises(cutover_maps.CutoverMapError) as caught:
        cutover_maps.load_map("no-such-system", data_dir=tmp_path)
    assert "legacy-v1" in str(caught.value)


def test_a_map_cannot_drop_a_column_no_row_can_be_read_without() -> None:
    """A map that forgets Qty would import a shelf of zeroes and report success."""
    broken = {
        "slug": "broken",
        "sheets": {"Items": {"names": ["Stock"], "columns": {"TradeName": ["Medicine"]}}},
    }
    with pytest.raises(cutover_maps.CutoverMapError) as caught:
        cutover_maps.map_from_dict(broken, origin="test")
    assert "Qty" in str(caught.value)


def test_a_map_cannot_invent_a_column() -> None:
    """A misspelled canonical key would silently drop the column it meant."""
    broken = {
        "slug": "typo",
        "sheets": {
            "Items": {
                "names": ["Stock"],
                "columns": {"TradeName": ["Medicine"], "Qty": ["Stock"], "CostPrise": ["Cost"]},
            }
        },
    }
    with pytest.raises(cutover_maps.CutoverMapError) as caught:
        cutover_maps.map_from_dict(broken, origin="test")
    message = str(caught.value)
    assert "CostPrise" in message
    assert "CostPrice" in message


def test_a_draft_map_names_the_headers_it_could_not_place(tmp_path: Path) -> None:
    """The first file from a system nobody has seen is when hand-writing a map is
    guessing. The draft maps what it recognises and lists the rest by name."""
    path = _write_other_system_file(tmp_path / "other-system.xlsx")
    mapping, unmatched = cutover_maps.draft_from_workbook(
        path, slug="drafted", name="Drafted from a real file"
    )
    # Nothing in this file matches the built-in vocabulary, so every header that
    # carries meaning the reader does not know is named for a person to place.
    assert unmatched.get("Items"), "the draft must not pretend it understood the file"
    assert "Medicine" in unmatched["Items"]
    assert mapping.sheet(cutover_maps.SHEET_ITEMS).names[0] == "Stock"


def test_the_builtin_map_is_the_documented_format() -> None:
    """One vocabulary, not two: the reader's constants are the built-in map, so the
    spec and the code cannot drift apart without this failing."""
    assert cutover_maps.LEGACY_V1.sheet("Items").columns == cutover_format.ITEM_COLUMNS
    assert cutover_maps.LEGACY_V1.sheet("Items").required == cutover_format.ITEM_REQUIRED_COLUMNS
    assert cutover_maps.LEGACY_V1.slug in cutover_maps.BUILTIN_MAPS


# ---------------------------------------------------------------------------
# 5.14 - the branch's own three figures arrive with the file
# ---------------------------------------------------------------------------


async def test_a_cutover_records_cash_stock_and_capital_as_drafts(
    db_session: Any, exported: dict[str, Any]
) -> None:
    """The screen states cash, stock and capital, and this import is the only path that
    puts a figure there: `cutover_import._record_operational_openings`, one `save_draft`
    per side through the service that owns the rules. A screen that states a figure
    nothing can record is a viewer for rows no path creates, so the proof is end to
    end - a real workbook, the real importer, and the three rows read back from the
    table, one figure each, no party on them and nothing in a ledger.
    """
    workbook = load_workbook(str(exported["path"]))
    sheet = workbook.create_sheet("OpeningBalances")
    sheet.append(["Side", "Amount", "Status", "ApprovedAt", "Note"])
    for side, amount in (("cash", "15000.00"), ("stock", "42000.00"), ("capital", "57000.00")):
        sheet.append([side, amount, "", "", ""])
    path = exported["path"].with_name("pharmacy-export-with-balances.xlsx")
    workbook.save(str(path))

    report = await _import(db_session, {**exported, "path": path})

    assert report.opening_balances["recorded"] == [
        "cash",
        "stock",
        "capital",
    ], report.opening_balances
    rows = (
        (
            await db_session.execute(
                text(
                    "SELECT side, status, total_amount, lines FROM opening_balances"
                    " WHERE branch_id = :br AND side IN ('cash', 'stock', 'capital')"
                    " ORDER BY side"
                ).bindparams(br=exported["branch_id"])
            )
        )
        .mappings()
        .all()
    )
    by_side = {row["side"]: row for row in rows}
    assert set(by_side) == {"cash", "stock", "capital"}, rows
    for side, amount in (("cash", "15000.00"), ("stock", "42000.00"), ("capital", "57000.00")):
        assert by_side[side]["status"] == "draft", by_side[side]
        assert Decimal(str(by_side[side]["total_amount"])) == Decimal(amount), by_side[side]
        # ONE FIGURE, NO PARTY: an operational side carries no lines, because it names
        # nobody - the figure belongs to the branch.
        assert by_side[side]["lines"] == [], by_side[side]

    # ...and none of it reaches a ledger: a party side posts on approval, and these
    # three never post at all (their entries are 11.9).
    ledger = (
        await db_session.execute(
            text(
                "SELECT count(*) FROM customer_ledger_entries"
                " WHERE branch_id = :br AND entry_type = 'opening_balance'"
            ).bindparams(br=exported["branch_id"])
        )
    ).scalar_one()
    assert ledger == 0


# The one refusal that a workbook cannot express, and why it still matters
# ---------------------------------------------------------------------------


async def test_a_catalogue_pack_of_zero_refuses_the_row_by_its_number(
    db_session: Any, exported: dict[str, Any], tmp_path: Path
) -> None:
    """`pack_size_invalid` is produced in two places, and only one of them is
    reachable from a file.

    The reader refuses a workbook whose `PackSize` is zero or negative, so the plan
    only ever sees a positive pack size from the file. What the plan can still see is
    a CATALOGUE item whose packaging says a box holds zero units: the pack content
    is the product of `qty_in_parent` over the levels below the box, and a zero there
    makes every pack of that item un-convertible. That is reachable from data the
    cutover reads, and not expressible in the workbook, so it is proved here by
    seeding the catalogue rather than by a row in the sample file.
    """
    from openpyxl import Workbook

    from pharmaos_api.medication_names import medication_name_key

    trade_name = f"Zero Pack {uuid.uuid4().hex[:6]}"
    medication_id = (
        await db_session.execute(
            text(
                "INSERT INTO medications (trade_name, name_key) VALUES (:n, :k) RETURNING id"
            ).bindparams(n=trade_name, k=medication_name_key(trade_name))
        )
    ).scalar_one()
    box = (
        await db_session.execute(text("SELECT id FROM units WHERE name_en = 'Box' LIMIT 1"))
    ).scalar_one()
    tablet = (
        await db_session.execute(text("SELECT id FROM units WHERE name_en = 'Tablet' LIMIT 1"))
    ).scalar_one()
    # Level 3 says one box holds ZERO tablets: a catalogue defect, and exactly the
    # shape that makes the multiplier zero.
    await db_session.execute(
        text(
            "INSERT INTO medication_packaging"
            " (medication_id, level, unit_id, name_ar, qty_in_parent, selling_price,"
            "  is_sellable, is_default_sale)"
            " VALUES (:m, 1, :box, 'علبة', NULL, 120.00, TRUE, FALSE),"
            "        (:m, 3, :tab, 'قرص', 0, 6.00, TRUE, TRUE)"
        ).bindparams(m=medication_id, box=box, tab=tablet)
    )
    await db_session.flush()

    workbook = Workbook()
    workbook.remove(workbook.active)
    sheet = workbook.create_sheet("Items")
    sheet.append(["TradeName", "Qty", "CostPrice", "BatchNo", "Expiry"])
    sheet.append([trade_name, 3, 96.00, "ZP-1", dt.date(2027, 8, 31)])
    path = tmp_path / "zero-pack.xlsx"
    workbook.save(str(path))

    plan = await cutover_import.plan_cutover(
        db_session,
        workbook=read_workbook(path),
        branch_id=exported["branch_id"],
        today=SWITCH,
    )

    assert plan.stock == [], "a pack of zero cannot be converted into units"
    rejection = next(row for row in plan.rejected if row.row == 2)
    assert rejection.reason == "pack_size_invalid"
    assert rejection.name == trade_name
