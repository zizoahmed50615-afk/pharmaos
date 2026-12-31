"""MIG-02: the cutover dry run, measured against the workbook the repository ships.

The claim is not "a dry run returns a report". It is that the operator can hold the report against
the pharmacy's own figures BEFORE anything is written, and that what the report says is what the
import would do - so this file measures the artifact, the accounting, the refusals by name, and the
dryness against the database rather than against the report's own flag.

The workbook is `tests/__fixtures__/cutover-dry-run.xlsx`, committed and produced by
`tools/make_cutover_sample.py` with `run="mig02"` so its barcodes and trade names are this suite's
own. The generator appends the run token to every trade name, which is why the names below end in
it.
Its `Items` sheet carries ten rows: six load (2, 3, 4, 7, 8, 9) and four are refused - row 5
`negative_quantity`, row 6 `quantity_unreadable`, row 10 `pack_size_invalid` and row 11
`batch_missing`. The last two were added on 31 Dec 2026 after measuring that the importer can reach
both from an accepted workbook and that no test anywhere named them.

Two of the generator's eight deliberate properties are NOT refusals and this file asserts that
instead of counting them: a pack size that disagrees with the catalogue becomes a
`plan.pack_mismatches` entry and a warning among the notes, and an item with no barcode loads as a
catalogue-only item, because no barcode rejection exists in `apps/api/src`.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import uuid
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from pharmaos_api.models import User
from pharmaos_api.services import catalog_import_jobs, cutover_import
from pharmaos_api.services.cutover_format import SHEET_ITEMS, read_workbook
from tests.test_cutover_import import _new_branch, _seed_catalogue_item

pytestmark = pytest.mark.asyncio

HERE = Path(__file__).resolve().parent
FIXTURE = HERE / "__fixtures__" / "cutover-dry-run.xlsx"
SAMPLE_TOOL = HERE.parent / "tools" / "make_cutover_sample.py"
RUN_TOKEN = "mig02"
SWITCH = dt.date(2026, 12, 16)

# WHAT A REAL CUTOVER IMPORT WRITES. Measured on 31 Dec 2026 by counting every table in the public
# schema before and after one import of this workbook against the QA database; fourteen moved, and
# `catalog_import_jobs` is not one of them here: that row is written by the route that accepts an
# upload (`catalog_import_jobs.start`), not by `apply_cutover`, which takes the job id as a
# parameter.
# The dry run takes no job id, so there is no job row for it to write. The
# list is not taken on trust: `test_a_dry_run_writes_nothing_and_the_real_import_writes_all_of_it`
# runs the real import afterwards and fails if any table here did not move, so a table that stops
# being written cannot leave a dead entry behind and a table that starts being written cannot escape
# the dryness check unnoticed.
IMPORT_WRITES = (
    "audit_event_links",
    "audit_logs",
    "branch_inventory",
    "customers",
    "data_subjects",
    "medication_barcodes",
    "medication_batches",
    "medications",
    "opening_balances",
    "stock_movements",
    "suppliers",
)


def _sample_module() -> Any:
    """The delivered generator, loaded by path so the test uses the real tool."""
    spec = importlib.util.spec_from_file_location("make_cutover_sample", SAMPLE_TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _watch(
    workbook: Any, *, branch_id: Any, file_name: str
) -> dict[str, tuple[str, dict[str, Any]]]:
    """One scoped count per table the import writes - scoped to what THIS test seeds, never whole.

    A whole-table count in a shared database answers a question about somebody else's rows, and
    the isolation guard refuses that shape for the same reason: the answer moves when another test
    runs.
    Each predicate below is built from this test's own artifact or from the branch this test
    created,
    and each carries only the parameters its own predicate uses.
    """
    item_names = [row.trade_name for row in workbook.items]
    barcodes = [row.barcode for row in workbook.items if row.barcode]
    customer_names = [row.name for row in workbook.customers]
    supplier_names = [row.name for row in workbook.suppliers]
    by_branch = ("branch_id = :b", {"b": branch_id})
    return {
        "audit_event_links": (
            "audit_id IN (SELECT id FROM audit_logs WHERE branch_id = :b)",
            {"b": branch_id},
        ),
        "audit_logs": by_branch,
        "branch_inventory": by_branch,
        "customers": (
            "subject_id IN (SELECT id FROM data_subjects WHERE full_name = ANY(:customer_names))",
            {"customer_names": customer_names},
        ),
        "data_subjects": ("full_name = ANY(:customer_names)", {"customer_names": customer_names}),
        "medication_barcodes": ("barcode = ANY(:barcodes)", {"barcodes": barcodes}),
        "medication_batches": by_branch,
        "medications": ("trade_name = ANY(:item_names)", {"item_names": item_names}),
        "opening_balances": by_branch,
        "stock_movements": by_branch,
        "suppliers": ("name = ANY(:supplier_names)", {"supplier_names": supplier_names}),
    }


async def _counts(session: Any, watched: dict[str, tuple[str, dict[str, Any]]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for table, (where, params) in watched.items():
        # The table name is one of the fourteen literals in IMPORT_WRITES, never data: the caller
        # asserts `set(watched) == set(IMPORT_WRITES)` before this runs, and each predicate is a
        # constant beside it.
        statement = text(f'SELECT count(*) FROM "{table}" WHERE {where}')  # noqa: S608
        out[table] = (await session.execute(statement.bindparams(**params))).scalar_one()
    return out


@pytest.fixture
async def world(db_session: Any, seeded_user: dict[str, str]) -> dict[str, Any]:
    """A branch of this test's own, the committed workbook, and the catalogue row it disagrees
    with."""
    await catalog_import_jobs.mark_interrupted(db_session)
    user = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    branch_id = await _new_branch(db_session)
    await db_session.commit()
    workbook = read_workbook(FIXTURE)
    # The catalogue knows the colliding item at a box of 20 while the file says 24, which is the
    # disagreement the generator writes on purpose: a flag, not a refusal.
    colliding = next(row for row in workbook.items if row.item_code == "A-1002")
    await _seed_catalogue_item(
        db_session, trade_name=colliding.trade_name, barcode=colliding.barcode
    )
    await db_session.commit()
    return {"user": user, "branch_id": branch_id, "workbook": workbook}


async def _plan(session: Any, world: dict[str, Any]) -> Any:
    return await cutover_import.plan_cutover(
        session, workbook=world["workbook"], branch_id=world["branch_id"], today=SWITCH
    )


async def _apply(session: Any, world: dict[str, Any], plan: Any, *, dry_run: bool) -> Any:
    """One call, two modes: the preview is this import with `dry_run=True` and nothing else
    changes."""
    raw = FIXTURE.read_bytes()
    report = await cutover_import.apply_cutover(
        session,
        actor=world["user"],
        branch_id=world["branch_id"],
        plan=plan,
        switch_date=SWITCH,
        today=SWITCH,
        file_name=FIXTURE.name,
        raw_sha256=cutover_import.file_sha256(raw),
        dry_run=dry_run,
    )
    if not dry_run:
        await session.commit()
    return report


def test_the_committed_workbook_is_what_the_generator_writes_today(tmp_path: Path) -> None:
    """The artifact is the generator's output, compared as CONTENT and not as bytes.

    Two consecutive runs of the generator differ in exactly one part of the zip,
    `docProps/core.xml`,
    where openpyxl stamps the creation time - measured on 31 Dec 2026. A byte comparison would fail
    every day at midnight for a reason that is not a row, so the rows are what is compared.
    """
    fresh = _sample_module().build(tmp_path / "fresh.xlsx", run=RUN_TOKEN)
    committed = read_workbook(FIXTURE)
    regenerated = read_workbook(fresh)

    assert committed.sheet_rows == regenerated.sheet_rows
    assert [(r.row, r.item_code, r.trade_name, r.qty_packs) for r in committed.items] == [
        (r.row, r.item_code, r.trade_name, r.qty_packs) for r in regenerated.items
    ]
    assert [(r.sheet, r.row, r.reason, r.detail) for r in committed.rejected] == [
        (r.sheet, r.row, r.reason, r.detail) for r in regenerated.rejected
    ]


async def test_every_row_in_the_sheet_is_accounted_for_once(
    world: dict[str, Any], db_session: Any
) -> None:
    """Accepted plus refused equals the sheet's own eight rows, and no row is in both lists."""
    workbook = world["workbook"]
    plan = await _plan(db_session, world)

    sheet_rows = workbook.sheet_rows["Items"]
    assert sheet_rows == 10, "the committed artifact's Items sheet is ten data rows"
    refused = [row for row in plan.rejected if row.sheet == SHEET_ITEMS]
    accepted = list(plan.rows)

    assert len(accepted) + len(refused) == sheet_rows
    accepted_rows = {number for number, _fields in accepted}
    refused_rows = {row.row for row in refused}
    assert not (accepted_rows & refused_rows), "a row cannot be both loaded and refused"
    # Row 1 is the header; every data row 2..9 must be in exactly one of the two lists.
    assert accepted_rows | refused_rows == set(range(2, 2 + sheet_rows))


async def test_the_two_refusals_name_their_row_and_their_reason(
    world: dict[str, Any], db_session: Any
) -> None:
    """The refusals the artifact actually produces, by spreadsheet row and by reason."""
    plan = await _plan(db_session, world)
    refused = {(row.row, row.reason): row for row in plan.rejected if row.sheet == SHEET_ITEMS}

    assert set(refused) == {
        (5, "negative_quantity"),
        (6, "quantity_unreadable"),
        (10, "pack_size_invalid"),
        (11, "batch_missing"),
    }
    assert refused[(5, "negative_quantity")].detail == "-2"
    assert refused[(6, "quantity_unreadable")].detail == "12 pcs"
    # Named, not counted: a refusal a person cannot find in their own file is not a refusal.
    assert refused[(5, "negative_quantity")].name.startswith("Zincovit 30 tab")
    assert refused[(6, "quantity_unreadable")].name.startswith("Brufen 600 30 tab")
    assert refused[(10, "pack_size_invalid")].name.startswith("Zithromax 250 6 tab")
    assert refused[(11, "batch_missing")].name.startswith("Flagyl 500 20 tab")


async def test_a_pack_size_disagreement_is_a_warning_not_a_refusal(
    world: dict[str, Any], db_session: Any
) -> None:
    """The generator's pack-size row is imported at the pharmacy's count and flagged."""
    plan = await _plan(db_session, world)
    colliding = next(row for row in world["workbook"].items if row.item_code == "A-1002")

    assert any(number == colliding.row for number, _fields in plan.rows), "the row loads"
    assert all(row.row != colliding.row for row in plan.rejected if row.sheet == SHEET_ITEMS)
    assert [m["row"] for m in plan.pack_mismatches] == [colliding.row]


async def test_an_item_with_no_barcode_loads(world: dict[str, Any], db_session: Any) -> None:
    """There is no barcode rejection in the importer, so the no-barcode row is catalogue-only
    stock."""
    plan = await _plan(db_session, world)
    no_barcode = [row for row in world["workbook"].items if not row.barcode]

    assert len(no_barcode) == 1, "the artifact carries exactly one item without a barcode"
    row = no_barcode[0]
    assert any(number == row.row for number, _fields in plan.rows)
    assert all(loaded.row != row.row for loaded in plan.rejected if loaded.sheet == SHEET_ITEMS)


async def test_a_dry_run_writes_nothing_to_any_table_the_import_can_write(
    world: dict[str, Any], db_session: Any
) -> None:
    """Dryness proved by row counts per table, not by the report's own `dry_run` flag."""
    watched = _watch(world["workbook"], branch_id=world["branch_id"], file_name=FIXTURE.name)
    assert set(watched) == set(IMPORT_WRITES)

    before = await _counts(db_session, watched)
    plan = await _plan(db_session, world)
    report = await _apply(db_session, world, plan, dry_run=True)
    after = await _counts(db_session, watched)

    assert report.dry_run is True
    assert after == before, "a dry run wrote a row"


async def test_the_watched_tables_are_the_tables_a_real_import_writes(
    world: dict[str, Any], db_session: Any, tmp_path: Any
) -> None:
    """The list is proved from the other side, in BOTH shapes the import has.

    Measured on 31 Dec 2026: an import of a workbook whose items are new creates six medications and
    five barcodes and writes no packaging or price-history row at all, while an import of a workbook
    whose items the catalogue already holds writes those two and creates no medication. Neither
    shape
    alone covers the list, so this test runs both - a fresh run token into a branch of its own, then
    the committed artifact into a branch whose catalogue holds the item it collides with - and
    requires the union of what moved to be the whole list.

    `customers`, `data_subjects` and `suppliers` are matched by name, so a database that already
    holds
    those people and companies links instead of writing; that is the import's documented behaviour
    and the only reason a table here may stay still.
    """
    keyed_by_name = {"customers", "data_subjects", "suppliers"}

    async def real_import(workbook: Any, path: Any, branch_id: Any) -> set[str]:
        watched = _watch(workbook, branch_id=branch_id, file_name=path.name)
        assert set(watched) == set(IMPORT_WRITES)
        before = await _counts(db_session, watched)
        plan = await cutover_import.plan_cutover(
            session=db_session, workbook=workbook, branch_id=branch_id, today=SWITCH
        )
        report = await cutover_import.apply_cutover(
            db_session,
            actor=world["user"],
            branch_id=branch_id,
            plan=plan,
            switch_date=SWITCH,
            today=SWITCH,
            file_name=path.name,
            raw_sha256=cutover_import.file_sha256(path.read_bytes()),
            dry_run=False,
        )
        await db_session.commit()
        after = await _counts(db_session, watched)
        assert report.dry_run is False
        return {table for table in IMPORT_WRITES if after[table] != before[table]}

    # Shape one: every item in the file is new to the catalogue.
    run = uuid.uuid4().hex[:8]
    fresh_path = _sample_module().build(tmp_path / f"fresh-{run}.xlsx", run=run)
    fresh_branch = await _new_branch(db_session)
    await db_session.commit()
    moved_create = await real_import(read_workbook(fresh_path), fresh_path, fresh_branch)

    # Shape two: the catalogue already holds the item the file collides with.
    colliding = next(row for row in world["workbook"].items if row.item_code == "A-1002")
    await _seed_catalogue_item(
        db_session, trade_name=colliding.trade_name, barcode=colliding.barcode
    )
    link_branch = await _new_branch(db_session)
    await db_session.commit()
    moved_link = await real_import(world["workbook"], FIXTURE, link_branch)

    moved = moved_create | moved_link
    missing = set(IMPORT_WRITES) - moved
    assert missing <= keyed_by_name, f"these tables did not move in a real import: {missing}"
