"""Part 2's exit condition, measured end to end: follow the screen's own text and get real stock.

THE SENTENCE THE PHARMACIST READS (`setup.catalog.columns`, apps/web/src/lib/i18n.ts) names the
sheet and the columns. This file does what that sentence says and nothing else: it builds a
workbook whose items sheet is called what the screen says, whose header is exactly the column names
the screen lists, and whose cells fill the ones the screen calls required. Then it uploads it
through the route the setup screen posts to (`POST /catalog/import`) and asks the two questions the
plan's exit condition asks:

  * is the quantity, the batch, the expiry and the shelf in the inventory tables the till reads -
    `medication_batches` and `branch_inventory` - rather than in `catalog_demo_stock`, which no
    inventory query reads and one command wipes?
  * does the readiness panel see it? "ready" must not be claimed before the till can see stock.

WHY THE COLUMNS ARE READ OUT OF THE SCREEN TEXT instead of written here: a test that carries its own
column list passes while the screen names a different one - which is the defect class this part
exists for. The header below is built from the screen's own words, so renaming a column in the
importer without renaming it on the screen fails here.

RED BEFORE GREEN: before 2026-12-30 the route read `wb.worksheets[0]` whatever it was called (so
the sheet half of the sentence was decoration), the template it hands out was named "القالب", and
the panel's stock summary read `catalog_demo_stock`. The sheet half now fails on the route (see
tests/test_workbook_sheet_names.py); this file measures the stock half.
"""

from __future__ import annotations

import datetime as dt
import io
import re
import uuid
from decimal import Decimal
from pathlib import Path

import openpyxl
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch
from pharmaos_api.services import first_run_readiness, inventory_service
from pharmaos_api.services.catalog_io_service import IMPORT_COLUMNS
from pharmaos_api.services.workbook_sheets import PIPELINE_ITEM_SHEET
from tests.test_catalog_io import (
    _fresh_rbac_seed,  # noqa: F401  (the autouse seed fixture)
    _post_import,
    admin,
    branch,
)

# pytest resolves fixtures by name, so a test signature may take `admin` and `branch` as parameters;
# naming them here keeps the import from reading as an unused redefinition.
REEXPORTED_FIXTURES = (admin, branch)

REPO = Path(__file__).resolve().parents[3]
I18N = REPO / "apps" / "web" / "src" / "lib" / "i18n.ts"
SCREEN_KEY = "setup.catalog.columns"

#: A date the importer accepts as a real expiry, far enough out that no shelf rule rejects it.
EXPIRY = dt.date(2031, 3, 31)
SHELF = "B2"
BATCH = "SCREEN-B1"
QUANTITY = Decimal("12")


def _screen_column_names() -> list[str]:
    """The columns the setup screen names, in the order the screen names them.

    Both language arms are read; the order kept is the first arm's (the Arabic screen the
    pharmacist in Egypt reads).
    """
    text = I18N.read_text(encoding="utf-8")
    values = [
        match.group(1)
        for match in re.finditer(rf"'{re.escape(SCREEN_KEY)}':\s*\n?\s*'((?:[^'\\]|\\.)*)'", text)
    ]
    assert values, f"{SCREEN_KEY} is missing from the screen text"
    ordered: list[str] = []
    for value in values:
        for column in IMPORT_COLUMNS:
            if column in ordered:
                continue
            if re.search(rf"(?<![A-Za-z0-9_]){re.escape(column)}(?![A-Za-z0-9_])", value):
                ordered.append(column)
    missing = [c for c in IMPORT_COLUMNS if c not in ordered]
    assert not missing, f"the setup screen never names these columns: {missing}"
    return ordered


def _workbook_as_the_screen_describes(branch_name: str) -> tuple[bytes, str]:
    """A one-row workbook: the sheet the screen names, the columns the screen lists."""
    columns = _screen_column_names()
    trade_name = f"SCREENPATH{uuid.uuid4().hex[:6].upper()} 500 MG 20 TAB"
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = PIPELINE_ITEM_SHEET
    sheet.append(columns)
    cells = {
        "trade_name_en": trade_name,
        "trade_name_ar": "دواء من نص الشاشة",
        "scientific_name": "Screenpathamide",
        "manufacturer": "Screen Path Manufacturing Co",
        "drug_class": "Analgesic",
        "route": "oral",
        "requires_prescription": "1",
        "controlled_substance": "0",
        "gtin": "",
        "price_egp": "17.50",
        # The branch column must name the branch the import writes into: POST /catalog/import
        # refuses a row that names another one.
        "branch": branch_name,
        "batch_number": BATCH,
        "expiry_date": EXPIRY.isoformat(),
        "quantity": str(QUANTITY),
        "purchase_price": "11.25",
        "reorder_point": "4",
        "min_stock_level": "4",
        "max_stock_level": "40",
        "shelf_location": SHELF,
    }
    sheet.append([cells.get(column, "") for column in columns])
    buffer = io.BytesIO()
    workbook.save(buffer)
    workbook.close()
    return buffer.getvalue(), trade_name


def _check(report: dict, key: str) -> dict:
    return next(check for check in report["checks"] if check["key"] == key)


async def test_stock_built_from_the_screens_own_text_lands_in_the_inventory_tables(
    admin, branch: Branch, db_session: AsyncSession
) -> None:
    """The exit condition: quantity, batch, expiry and shelf in the tables the till reads."""
    client, csrf = admin
    payload, trade_name = _workbook_as_the_screen_describes(branch.name)

    before = await inventory_service.shelf_stock_summary(db_session)

    response = await _post_import(client, csrf, branch.id, payload, dry_run=False)
    assert response.status_code == 200, response.text
    report = response.json()["data"]
    assert report["outcome"] == "applied", report.get("rejected")

    row = (await db_session.execute(text("""
                SELECT b.quantity, b.batch_number, b.expiry_date, b.status,
                       bi.shelf_location, b.id
                  FROM medication_batches b
                  JOIN medications m ON m.id = b.medication_id
                  LEFT JOIN branch_inventory bi
                    ON bi.medication_id = b.medication_id AND bi.branch_id = b.branch_id
                 WHERE m.trade_name = :name
                """).bindparams(name=trade_name))).one_or_none()
    assert row is not None, (
        "the imported quantity is not in medication_batches: the file followed the screen's text "
        "and the stock landed somewhere the till cannot read"
    )
    quantity, batch_number, expiry, status, shelf, batch_id = row
    assert Decimal(str(quantity)) == QUANTITY, quantity
    assert batch_number == BATCH, batch_number
    assert expiry == EXPIRY, expiry
    assert status == "active", status
    assert (
        shelf == SHELF
    ), f"the shelf column the screen names did not reach branch_inventory: {shelf!r}"

    movement = (await db_session.execute(text("""
                SELECT movement_type FROM stock_movements
                 WHERE batch_id = :batch ORDER BY created_at DESC LIMIT 1
                """).bindparams(batch=batch_id))).scalar_one()
    assert movement == "opening_in", (
        f"an imported opening balance was recorded as {movement!r}, which reads as money the "
        "pharmacy spent with a distributor"
    )

    after = await inventory_service.shelf_stock_summary(db_session)
    assert after["sellable_items"] == before["sellable_items"] + 1, (before, after)
    assert after["items_with_batches"] == before["items_with_batches"] + 1, (before, after)


async def test_the_readiness_panel_sees_the_imported_stock(
    admin, branch: Branch, db_session: AsyncSession
) -> None:
    """The panel's own stock check turns green on what the screen's file imported.

    Measured as a delta against the shared QA database, and through the panel's own query
    (`first_run_readiness.build`), so the number asserted is the number the screen shows.
    """
    client, csrf = admin
    payload, _ = _workbook_as_the_screen_describes(branch.name)

    before = _check(await first_run_readiness.build(db_session), first_run_readiness.CHECK_STOCK)

    response = await _post_import(client, csrf, branch.id, payload, dry_run=False)
    assert response.status_code == 200, response.text
    assert response.json()["data"]["outcome"] == "applied", response.text

    report = await first_run_readiness.build(db_session)
    after = _check(report, first_run_readiness.CHECK_STOCK)
    assert after["status"] == first_run_readiness.VERIFIED, after
    assert first_run_readiness.CHECK_STOCK not in report["open_blocking"], report["open_blocking"]
    assert after["facts"]["sellable_items"] == before["facts"]["sellable_items"] + 1, (
        before,
        after,
    )


def test_no_screen_calls_the_staged_pipeline_import() -> None:
    """2.3: the pipeline's workbook upload stays OUT OF THE PHARMACIST'S REACH.

    The plan's words are «مسار استيراد واحد يعرضه المعالج، وحذف الثالث من متناول الصيدلية» - one
    import path shown by the wizard, the third out of the pharmacist's reach. It says out of reach,
    not deleted, and the decision on 2026-12-30 was to keep the endpoint: `POST
    /api/v1/catalog/pipeline/batches` accepts a workbook, stages it through the six-step review
    pipeline, writes catalog and no stock, and is API-only - no screen, no test, no caller in
    apps/web. The screen's one path is `POST /api/v1/catalog/import`, which is what the setup wizard
    and the catalogue screen both call.

    "No screen calls it" is a fact that quietly stops being true the first time someone wires a
    screen to it, so it is asserted here rather than written in a comment. If a screen ever needs
    the staged pipeline, this fails and the decision gets taken again on purpose.
    """
    web_src = REPO / "apps" / "web" / "src"
    offenders: list[str] = []
    for path in sorted(web_src.rglob("*")):
        if not path.is_file() or path.suffix not in {".ts", ".tsx"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for needle in ("pipeline/batches", "catalog/pipeline"):
            if needle in text:
                offenders.append(f"{path.relative_to(REPO)}: {needle}")
    assert offenders == [], (
        "a screen now calls the staged pipeline's workbook upload, which 2.3 keeps out of the "
        "pharmacist's reach: " + "; ".join(offenders)
    )

    api_client = (web_src / "lib" / "api.ts").read_text(encoding="utf-8")
    assert "'/api/v1/catalog/import'" in api_client, (
        "the web client no longer calls the one catalogue import path the wizard shows; if the "
        "route moved, this guard is measuring nothing"
    )
