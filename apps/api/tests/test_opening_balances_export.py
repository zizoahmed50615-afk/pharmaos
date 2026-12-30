"""5.14's third clause: the balances appear in the export.

The row's exit condition has three parts - recorded, matching the operational balances, and
visible in the export - and the third had nowhere to happen: this tree could read a cutover
workbook and had no writer, so a branch's own figures left the building only as database rows.

WHAT IS ASSERTED HERE, in the order the clause states it:
  1. a branch with all five sides recorded exports a workbook, and the file carries one row per side
     with its figure and its status;
  2. THE FILE PHARMACOS WRITES IS A FILE PHARMACOS CAN READ - the same bytes go back through
     `cutover_format.read_workbook`, which is the only thing that makes an export a handover rather
     than a document;
  3. the figures survive the round trip to the cent, and the provenance says which branch and which
     day the file describes.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch
from pharmaos_api.services import cutover_export, opening_balance_service
from pharmaos_api.services.cutover_format import (
    SHEET_BALANCES,
    SHEET_INFO,
    SHEET_ITEMS,
    read_workbook,
)
from pharmaos_api.timeutil import pharmacy_today
from tests.test_opening_balances import actor, branch
from tests.test_opening_balances_operational import _approve, _draft, _shelf_worth

REEXPORTED_FIXTURES = (actor, branch)


async def _party(db_session: AsyncSession, *, branch_id, side: str):
    """A customer or a supplier, created through the tables that own them.

    A customer is a DATA SUBJECT first - `customers.subject_id` is not nullable, because erasure
    scrubs the person and leaves the account - so the fixture makes both rows rather than
    inserting a customer that points at nothing.
    """
    if side == "supplier":
        return (
            await db_session.execute(
                text("INSERT INTO suppliers (name) VALUES ('مورد اختبار') RETURNING id")
            )
        ).scalar_one()
    subject = (
        await db_session.execute(
            text(
                "INSERT INTO data_subjects (full_name, status)"
                " VALUES ('عميل اختبار', 'active') RETURNING id"
            )
        )
    ).scalar_one()
    return (
        await db_session.execute(
            text("INSERT INTO customers (subject_id) VALUES (:s) RETURNING id"),
            {"s": subject},
        )
    ).scalar_one()


async def _record_five_sides(db_session: AsyncSession, branch: Branch, actor) -> None:
    """Cash 1,000 and stock 4,000, then capital as the figure they imply, then the party sides."""
    customer_id = await _party(db_session, branch_id=branch.id, side="customer")
    supplier_id = await _party(db_session, branch_id=branch.id, side="supplier")
    await _shelf_worth(db_session, branch, "4000.00")
    await _draft(db_session, branch, actor, "cash", "1000.00")
    await _draft(db_session, branch, actor, "stock", "4000.00")
    await _draft(db_session, branch, actor, "customer", "500.00", party_id=customer_id)
    await _draft(db_session, branch, actor, "supplier", "250.00", party_id=supplier_id)
    # capital = cash + stock + customers - suppliers = 1000 + 4000 + 500 - 250
    await _draft(db_session, branch, actor, "capital", "5250.00")
    for side in ("cash", "stock", "customer", "supplier", "capital"):
        await _approve(db_session, branch, actor, side)


async def test_the_export_carries_all_five_sides_and_reads_back(
    db_session: AsyncSession, branch: Branch, actor, tmp_path: Path
) -> None:
    await _record_five_sides(db_session, branch, actor)

    payload = await cutover_export.build_opening_balances_workbook(
        db_session, branch_id=branch.id, exported_at=dt.datetime(2026, 12, 30, 9, 0, tzinfo=dt.UTC)
    )
    path = tmp_path / "opening-balances-roundtrip.xlsx"
    path.write_bytes(payload)

    # (2) THE FILE IS THE READER'S FORMAT, AND THAT IS MEASURED RATHER THAN ASSUMED. The
    # workbook goes back through `cutover_format.read_workbook`, the same reader an imported
    # cutover file goes through - which is the only thing that makes an export a handover
    # instead of a document. The Items sheet is there with its headers and no rows, because the
    # format refuses a file without it and this export carries no stock lines.
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        assert set(workbook.sheetnames) == {
            SHEET_ITEMS,
            SHEET_INFO,
            SHEET_BALANCES,
        }, workbook.sheetnames
    finally:
        workbook.close()
    parsed = read_workbook(path)
    assert parsed.sheet_rows[SHEET_BALANCES] == 5, parsed.sheet_rows
    assert {row.side for row in parsed.balances} == {
        "customer",
        "supplier",
        "cash",
        "stock",
        "capital",
    }, parsed.balances
    assert parsed.balances[2].amount == Decimal("1000.00"), parsed.balances

    rows = read_balances_sheet(path)
    assert [r["Side"] for r in rows] == ["customer", "supplier", "cash", "stock", "capital"], rows
    by_side = {r["Side"]: r for r in rows}
    assert by_side["cash"]["Amount"] == "1000.00", by_side["cash"]
    assert by_side["stock"]["Amount"] == "4000.00", by_side["stock"]
    assert by_side["capital"]["Amount"] == "5250.00", by_side["capital"]
    assert {r["Status"] for r in rows} == {"approved"}, rows

    info = read_info_sheet(path)
    assert info["Branch"] == branch.name, info
    assert info["RowCount"] == "5", info
    assert info["ExportedAt"].startswith("2026-12-30"), info


async def test_the_exported_figures_are_the_recorded_ones(
    db_session: AsyncSession, branch: Branch, actor, tmp_path: Path
) -> None:
    """The export is a reading of the record, not a second opinion about it."""
    await _record_five_sides(db_session, branch, actor)
    state = await opening_balance_service.get_state(db_session, branch_id=branch.id)
    recorded = {
        side["side"]: Decimal(str(side["total_amount"]))
        for side in state["sides"]
        if side.get("total_amount") is not None
    }
    payload = await cutover_export.build_opening_balances_workbook(db_session, branch_id=branch.id)
    path = tmp_path / "opening-balances-figures.xlsx"
    path.write_bytes(payload)
    exported = {r["Side"]: Decimal(r["Amount"]) for r in read_balances_sheet(path)}
    assert exported == recorded, {"exported": exported, "recorded": recorded}


def read_balances_sheet(path: str) -> list[dict[str, str]]:
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = workbook[SHEET_BALANCES]
        rows = list(sheet.iter_rows(values_only=True))
    finally:
        workbook.close()
    header = [str(cell) for cell in rows[0]]
    return [
        {header[i]: ("" if cell is None else str(cell)) for i, cell in enumerate(row)}
        for row in rows[1:]
    ]


def read_info_sheet(path: str) -> dict[str, str]:
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        rows = list(workbook[SHEET_INFO].iter_rows(values_only=True))
    finally:
        workbook.close()
    return {str(row[0]): str(row[1]) for row in rows[1:] if row and row[0] is not None}


async def test_the_export_imports_into_a_second_branch(
    db_session: AsyncSession, branch: Branch, actor, tmp_path: Path
) -> None:
    """THE ROUND TRIP THE ROW ASKS FOR: out of one branch, back into another.

    A file PharmaOS writes that only PharmaOS's own test can read is not a handover. This one is
    parsed by the same reader an imported cutover file goes through, planned by the same
    planner, and written by the same writer - into a SECOND branch - and what lands is the three
    operational figures as drafts, because a figure nobody signed is not a fact.
    """
    from pharmaos_api.services import cutover_import
    from pharmaos_api.services.cutover_format import read_workbook

    await _record_five_sides(db_session, branch, actor)
    payload = await cutover_export.build_opening_balances_workbook(db_session, branch_id=branch.id)
    path = tmp_path / "opening-balances-into-second-branch.xlsx"
    path.write_bytes(payload)

    second = Branch(
        name=f"فرع التحويل {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP"
    )
    db_session.add(second)
    await db_session.commit()

    workbook = read_workbook(path)
    plan = await cutover_import.plan_cutover(
        db_session, workbook=workbook, branch_id=second.id, today=pharmacy_today()
    )
    report = await cutover_import.apply_cutover(
        db_session,
        actor=actor,
        branch_id=second.id,
        plan=plan,
        switch_date=pharmacy_today(),
        today=pharmacy_today(),
        file_name="opening-balances.xlsx",
        raw_sha256="0" * 64,
    )
    await db_session.commit()

    # The three the row is about were recorded; the two party sides came in through their own
    # sheets, which this export does not carry, so the writer reports them as absent rather than
    # inventing them.
    assert report.opening_balances["recorded"] == [
        "cash",
        "stock",
        "capital",
    ], report.opening_balances
    assert report.opening_balances["skipped_existing"] == 0, report.opening_balances

    state = await opening_balance_service.get_state(db_session, branch_id=second.id)
    by_side = {side["side"]: side for side in state["sides"]}
    assert by_side["cash"]["state"] == "draft", by_side["cash"]
    assert by_side["stock"]["state"] == "draft", by_side["stock"]
    assert by_side["capital"]["state"] == "draft", by_side["capital"]
    assert Decimal(str(by_side["cash"]["total_amount"])) == Decimal("1000.00"), by_side["cash"]
    assert Decimal(str(by_side["stock"]["total_amount"])) == Decimal("4000.00"), by_side["stock"]
    assert Decimal(str(by_side["capital"]["total_amount"])) == Decimal("5250.00"), by_side[
        "capital"
    ]

    # AND NOTHING REACHED A LEDGER: the row's whole point is that these are operational data, not
    # entries. The party sides of the second branch are untouched because the file carried none.
    ledger = (
        await db_session.execute(
            text(
                "SELECT (SELECT COUNT(*) FROM customer_ledger_entries WHERE branch_id = :b)"
                "     + (SELECT COUNT(*) FROM supplier_ledger_entries WHERE branch_id = :b)"
            ).bindparams(b=second.id)
        )
    ).scalar_one()
    assert int(ledger) == 0, ledger
