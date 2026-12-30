"""Move a pharmacy's existing data into PharmaOS from the export we defined.

The services that do the writing already exist and nothing in production called
them: ``pilot_import.apply_import`` for the catalogue and the shelf,
``pilot_import.apply_customer_opening_balances`` for what customers owe,
``pilot_import.apply_supplier_opening_balances`` for what the pharmacy owes its
distributors. This module is the caller. It adds no second way to write stock, no
second ledger and no second catalogue: every row that lands goes through those
functions, in one transaction, so a failure at row 9,000 leaves the shelf exactly
as it was.

WHAT IT DOES THAT THEY DO NOT:

  * reads a workbook a real system would print (see cutover_format and
    docs/cutover-export-format.md) instead of a dict of rows;
  * converts the pharmacy's PACKS into the item's smallest unit, because batches
    are stored in the smallest unit and "3 boxes" is not a quantity until you
    know what a box holds - and says so, loudly, when the file's pack level and
    the catalogue's disagree;
  * reports every line it will not load, with the spreadsheet row number, and
    loads the rest: one bad line in a 30,000-row export is the operator's typo;
  * recognises a lot that is already on the shelf, so a corrected file re-run
    does not double the stock;
  * keeps the supplier's invoice numbers, so a debt carried over is payable one
    invoice at a time instead of one anonymous lump.

WHAT IT DOES NOT DO, and says so in the report: it has never been run against a
real pharmacy's export. The format is the one written in docs/cutover-export-
format.md, the file is synthetic, and that is a known limit of this path, not a
blocker for building it.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import bindparam, text

from pharmaos_api.medication_names import medication_name_key
from pharmaos_api.models import Medication, Supplier
from pharmaos_api.services import pilot_import
from pharmaos_api.services.cutover_format import (
    SHEET_CUSTOMERS,
    SHEET_INVOICES,
    SHEET_ITEMS,
    SHEET_SUPPLIERS,
    CutoverFormatError,
    RejectedRow,
    StockRow,
    WorkbookRows,
    quantize_cost,
    quantize_money,
    quantize_qty,
    read_workbook,
)
from pharmaos_api.timeutil import pharmacy_today

SOURCE_SYSTEM = "legacy_cutover_v1"

#: How many item names go into one reconciliation query: one round trip for a
#: normal file, small enough that a 30,000-row export cannot build a statement the
#: driver refuses.
_RECONCILE_CHUNK = 1000

#: The Items sheet's columns as pilot_import's ColumnMapping sees them.
CUTOVER_MAPPING = pilot_import.ColumnMapping(
    source_system=SOURCE_SYSTEM,
    trade_name="TradeName",
    trade_name_alt="TradeNameAr",
    barcode="Barcode",
    quantity="Qty",
    purchase_price="CostPrice",
    selling_price="RetailPrice",
    batch="BatchNo",
    expiry="Expiry",
    shelf_location="Shelf",
    internal_code="ItemCode",
)

#: The customer and supplier sheets are the same two columns everywhere, so one
#: mapping describes both. pilot_import reads it per sheet.
CUSTOMER_MAPPING = pilot_import.OpeningBalanceMapping(
    source_system=SOURCE_SYSTEM, name="Name", balance="Balance", phone="Phone", notes="Notes"
)
SUPPLIER_MAPPING = pilot_import.OpeningBalanceMapping(
    source_system=SOURCE_SYSTEM, name="Name", balance="Balance", phone="Phone", notes="Notes"
)


@dataclass(frozen=True)
class PlannedStock:
    """One Items line, converted to what the item's batch ledger stores.

    ``base_quantity`` is in the item's SMALLEST unit, which is what
    ``medication_batches.quantity`` means everywhere in the product. That is why
    the pack level matters: 3 boxes of 20 is 60 tablets, and 3 boxes of 30 is 90.
    """

    row: int
    trade_name: str
    barcode: str
    base_quantity: Decimal
    base_cost: Decimal | None
    multiplier: Decimal
    pack_size: Decimal | None
    retail_price: Decimal | None
    catalogue_pack: Decimal | None
    pack_source: str
    #: The lot's own identity, kept so the reconciliation can name the batch it
    #: expects on the shelf and so the shelf can say whose goods they are.
    batch_number: str = ""
    expiry: dt.date | None = None
    supplier: str = ""


@dataclass
class CutoverPlan:
    """What the file would do, worked out before anything is written."""

    workbook: WorkbookRows
    stock: list[PlannedStock] = field(default_factory=list)
    rows: list[tuple[int, dict[str, object]]] = field(default_factory=list)
    by_barcode: dict[str, str] = field(default_factory=dict)
    by_name: dict[str, str] = field(default_factory=dict)
    pack_mismatches: list[dict[str, object]] = field(default_factory=list)
    pack_size_assumed: list[dict[str, object]] = field(default_factory=list)
    lot_already_on_shelf: list[dict[str, object]] = field(default_factory=list)
    rejected: list[RejectedRow] = field(default_factory=list)


@dataclass
class CutoverReport:
    """The run's own account of itself: counts, line numbers, and what it left out."""

    file_name: str
    file_sha256: str
    source_system: str
    exported_at: str
    branch_id: str
    switch_date: str
    dry_run: bool
    items: dict[str, object] = field(default_factory=dict)
    customers: dict[str, object] = field(default_factory=dict)
    suppliers: dict[str, object] = field(default_factory=dict)
    invoices: dict[str, object] = field(default_factory=dict)
    #: The branch's own three figures (plan ٥.١٤): which sides the file carried and which the branch
    #: already had stated, so a handover that skipped one says so instead of looking complete.
    opening_balances: dict[str, object] = field(default_factory=dict)
    rejected: list[dict[str, object]] = field(default_factory=list)
    pack_mismatches: list[dict[str, object]] = field(default_factory=list)
    lot_already_on_shelf: list[dict[str, object]] = field(default_factory=list)
    #: Which column map read the file, and the batch-by-batch reconciliation of
    #: what it said against what the shelf now holds (plan task 7.4).
    map_slug: str = ""
    map_name: str = ""
    #: The import job this run belongs to. The switch-day sign-off is recorded
    #: against it (`import-reconcile --job <id> --sign-off`), so the operator has to
    #: be able to read the id off the run rather than hunt for it in the database.
    import_job_id: str = ""
    reconciliation: dict[str, object] = field(default_factory=dict)
    history: dict[str, object] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, object]:
        return {
            "file_name": self.file_name,
            "file_sha256": self.file_sha256,
            "source_system": self.source_system,
            "exported_at": self.exported_at,
            "branch_id": self.branch_id,
            "switch_date": self.switch_date,
            "dry_run": self.dry_run,
            "items": self.items,
            "customers": self.customers,
            "suppliers": self.suppliers,
            "invoices": self.invoices,
            "opening_balances": self.opening_balances,
            "rejected_rows": self.rejected,
            "pack_mismatches": self.pack_mismatches,
            "lots_already_on_shelf": self.lot_already_on_shelf,
            "import_job_id": self.import_job_id,
            "column_map": {"slug": self.map_slug, "name": self.map_name},
            "reconciliation": self.reconciliation,
            "history": self.history,
            "notes": self.notes,
        }


def file_sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


async def _catalogue_indexes(
    session: Any,
) -> tuple[dict[str, str], dict[str, str], dict[str, Decimal]]:
    """Every catalogue item, indexed for linking, plus its pack content.

    The pack content is the product of ``qty_in_parent`` over the levels below the
    box - the same number ``catalog_service.smallest_unit_factor(level=1)``
    returns - read in one query for the whole catalogue instead of one per row.
    An item with a single level has a pack content of 1: its smallest unit IS the
    pack, so a quantity in packs needs no conversion.
    """
    medications = (
        await session.execute(
            text(
                "SELECT id::text AS medication_id, trade_name, trade_name_ar"
                " FROM medications WHERE NOT is_deleted"
            )
        )
    ).all()
    barcodes = (
        await session.execute(
            text(
                "SELECT medication_id::text AS medication_id, barcode FROM medication_barcodes"
                " WHERE NOT is_deleted AND is_primary ORDER BY created_at, id"
            )
        )
    ).all()

    entries: list[dict[str, object]] = [
        {"medication_id": row[0], "trade_name_en": row[1]} for row in medications
    ]
    by_barcode, by_name = pilot_import.catalogue_indexes(entries)
    for medication_id, barcode in barcodes:
        usable = pilot_import.usable_barcode(barcode)
        if usable:
            by_barcode.setdefault(usable, medication_id)
    # An item the pharmacy knows by its Arabic name must link, not be created a
    # second time beside the item that already carries that name.
    arabic = [{"medication_id": row[0], "trade_name_en": row[2]} for row in medications if row[2]]
    _ar_barcode, by_name_ar = pilot_import.catalogue_indexes(arabic)
    for name, medication_id in by_name_ar.items():
        by_name.setdefault(name, medication_id)

    pack_content: dict[str, Decimal] = {}
    incomplete: set[str] = set()
    for medication_id, qty_in_parent in (
        await session.execute(
            text(
                "SELECT medication_id::text AS medication_id, qty_in_parent"
                " FROM medication_packaging WHERE NOT is_deleted AND level > 1"
            )
        )
    ).all():
        if qty_in_parent is None:
            # A chain with a hole cannot be converted. Marked and handled per row
            # rather than raising here: one broken catalogue item must not stop
            # the other 30,000 rows.
            incomplete.add(medication_id)
            continue
        pack_content[medication_id] = pack_content.get(medication_id, Decimal(1)) * Decimal(
            qty_in_parent
        )
    for medication_id in incomplete:
        pack_content.pop(medication_id, None)
    return by_barcode, by_name, pack_content


async def _lots_on_shelf(session: Any, branch_id: Any) -> set[tuple[str, str, str]]:
    """Every (item, lot, expiry) already recorded at this branch.

    A corrected file is re-run after the operator fixes one line, and the second
    run would otherwise receive the same lot twice and double the shelf. The
    identity used is the lot the pharmacy printed on the carton.
    """
    rows = (
        await session.execute(
            text(
                "SELECT medication_id::text AS medication_id, batch_number,"
                " expiry_date::text AS expiry FROM medication_batches"
                " WHERE branch_id = :b AND NOT is_deleted"
            ).bindparams(b=branch_id)
        )
    ).all()
    return {(row[0], str(row[1]), str(row[2])) for row in rows}


def _plain(value: Decimal) -> str:
    """A decimal without trailing zeros: 20.000 reads as 20 to a pharmacist."""
    return format(value.normalize(), "f")


def _multiplier(row: StockRow, catalogue_pack: Decimal | None) -> tuple[Decimal, str]:
    """How many smallest units one of the pharmacy's packs holds, and where the
    number came from.

    The catalogue's own pack level wins when the file is silent about it, because
    the catalogue is the record of what this item's box contains. When the file
    states a pack size it is used as given - the pharmacy counted what is
    physically on their shelf - and a disagreement is reported.
    """
    if catalogue_pack is None or catalogue_pack == 1:
        # Single-level item: the pack IS the smallest unit, so a pack is a unit.
        return Decimal(1), "pack_is_smallest_unit"
    if row.pack_size is None:
        return catalogue_pack, "catalogue_pack_size"
    return row.pack_size, "file_pack_size"


async def plan_cutover(
    session: Any,
    *,
    workbook: WorkbookRows,
    branch_id: Any,
    today: dt.date | None = None,
) -> CutoverPlan:
    """Work out what the file would do. Reads only: no row is written."""
    by_barcode, by_name, pack_content = await _catalogue_indexes(session)
    on_shelf = await _lots_on_shelf(session, branch_id)
    plan = CutoverPlan(workbook=workbook, by_barcode=by_barcode, by_name=by_name)
    plan.rejected.extend(workbook.rejected)

    for row in workbook.items:
        medication_id = None
        if row.barcode:
            medication_id = by_barcode.get(pilot_import.usable_barcode(row.barcode) or "")
        if medication_id is None:
            medication_id = by_name.get(medication_name_key(row.trade_name))

        catalogue_pack = pack_content.get(medication_id) if medication_id else None
        multiplier, pack_source = _multiplier(row, catalogue_pack)
        if multiplier <= 0:
            plan.rejected.append(
                RejectedRow(SHEET_ITEMS, row.row, "pack_size_invalid", name=row.trade_name)
            )
            continue

        base_quantity = quantize_qty(row.qty_packs * multiplier)
        base_cost = (
            quantize_cost(row.cost_per_pack / multiplier) if row.cost_per_pack is not None else None
        )

        catalogue_size = catalogue_pack if catalogue_pack is not None else None
        if (
            medication_id is not None
            and catalogue_size is not None
            and row.pack_size is not None
            and row.pack_size != catalogue_size
        ):
            # Not a rejection: their shelf holds what it holds. It is a flag,
            # because the same name at a different pack size is either a
            # different pack of the same medicine (the price per box is wrong)
            # or a different medicine (the link is wrong).
            plan.pack_mismatches.append(
                {
                    "sheet": SHEET_ITEMS,
                    "row": row.row,
                    "trade_name": row.trade_name,
                    "catalogue_pack_size": _plain(catalogue_size),
                    "file_pack_size": _plain(row.pack_size),
                    "packs": str(row.qty_packs),
                    "units_imported": str(base_quantity),
                    "units_if_catalogue_pack": str(quantize_qty(row.qty_packs * catalogue_size)),
                }
            )
        if pack_source == "catalogue_pack_size" and catalogue_size is not None:
            plan.pack_size_assumed.append(
                {
                    "sheet": SHEET_ITEMS,
                    "row": row.row,
                    "trade_name": row.trade_name,
                    "assumed_pack_size": _plain(catalogue_size),
                }
            )

        if row.carries_stock and medication_id is not None and row.expiry is not None:
            key = (medication_id, row.batch_number, row.expiry.isoformat())
            if key in on_shelf:
                # The lot is already recorded: receiving it again would double
                # the shelf. Counted with its line number so the operator sees
                # which rows a re-run recognised instead of silently skipping.
                plan.lot_already_on_shelf.append(
                    {
                        "sheet": SHEET_ITEMS,
                        "row": row.row,
                        "trade_name": row.trade_name,
                        "batch_number": row.batch_number,
                        "expiry": row.expiry.isoformat(),
                    }
                )
                continue

        plan.stock.append(
            PlannedStock(
                row=row.row,
                trade_name=row.trade_name,
                barcode=row.barcode,
                base_quantity=base_quantity,
                base_cost=base_cost,
                multiplier=multiplier,
                pack_size=row.pack_size,
                retail_price=row.retail_price,
                catalogue_pack=catalogue_pack,
                pack_source=pack_source,
                batch_number=row.batch_number,
                expiry=row.expiry,
                supplier=row.supplier,
            )
        )
        plan.rows.append(
            (
                row.row,
                {
                    "TradeName": row.trade_name,
                    "TradeNameAr": row.trade_name_ar,
                    "Barcode": row.barcode,
                    "Qty": base_quantity,
                    "CostPrice": base_cost,
                    "RetailPrice": row.retail_price,
                    "BatchNo": row.batch_number,
                    "Expiry": row.expiry,
                    "Shelf": row.shelf,
                    "ItemCode": row.item_code,
                    "Supplier": row.supplier,
                },
            )
        )
    return plan


def _item_notes(plan: CutoverPlan) -> list[str]:
    """What the operator has to know that the counts do not say."""
    notes: list[str] = []
    if plan.pack_mismatches:
        notes.append(
            f"{len(plan.pack_mismatches)} row(s) carry a pack size that differs from the"
            " catalogue's for the same item. They were imported at the pharmacy's count -"
            " the shelf holds what it holds - and listed under pack_mismatches with their"
            " line numbers. Check whether the item is the pack you think it is before the"
            " first sale."
        )
    if plan.pack_size_assumed:
        notes.append(
            f"{len(plan.pack_size_assumed)} row(s) named no pack size for an item whose"
            " catalogue pack is deeper than the pack itself, so the catalogue's pack"
            " content was used to convert the quantity."
        )
    if plan.lot_already_on_shelf:
        notes.append(
            "stock_at_cost is what THIS run received, not the whole shelf: the lots above"
            " were already there and are not counted again."
        )
        notes.append(
            f"{len(plan.lot_already_on_shelf)} row(s) name a lot that is already recorded"
            " at this branch and were not received again. A re-run of a corrected file"
            " therefore adds only what is new; a corrected quantity for an existing lot"
            " has to go through a stock adjustment, not this import."
        )
    if plan.workbook.info.get("System") and plan.workbook.info.get("ExportedAt"):
        notes.append(
            "The workbook says it came from "
            f"{plan.workbook.info['System']} on {plan.workbook.info['ExportedAt']}."
        )
    return notes


async def _opening_balances_posted(session: Any, *, branch_id: Any, side: str) -> bool:
    """Has this branch already been opened on this side of the books?

    Opening balances are the state of a branch on the day it opened in PharmaOS,
    so they exist once. A corrected file is re-uploaded to land the rows the
    operator fixed - and without this check every customer balance and every
    supplier invoice posts a second time, which the pharmacy discovers when they
    reconcile, long after it has been believed. The lot side of the same run is
    already protected by (item, lot, expiry); this is the money side.
    """
    if side == "customer":
        statement = text(
            "SELECT 1 FROM customer_ledger_entries"
            " WHERE branch_id = :b AND entry_type = 'opening_balance' AND NOT is_deleted"
            " LIMIT 1"
        )
    else:
        statement = text(
            "SELECT 1 FROM supplier_ledger_entries"
            " WHERE branch_id = :b AND entry_type = 'opening_balance' AND NOT is_deleted"
            " LIMIT 1"
        )
    return (
        await session.execute(statement.bindparams(b=branch_id))
    ).scalar_one_or_none() is not None


async def _opening_draft_exists(session: Any, *, branch_id: Any, side: str) -> bool:
    """Is there an unapproved opening-balance DRAFT for this branch and side?

    A draft is not "already imported": nothing of it is in the ledger, so a
    corrected file must be able to replace it. The pass therefore runs and the new
    draft replaces the old one in place (version up) rather than stacking a second
    claim next to it.
    """
    return (
        await session.execute(
            text(
                "SELECT 1 FROM opening_balances"
                " WHERE branch_id = :b AND side = :s AND status = 'draft' AND NOT is_deleted"
                " LIMIT 1"
            ).bindparams(b=branch_id, s=side)
        )
    ).scalar_one_or_none() is not None


async def _create_sellable_packs(
    session: Any, *, actor: Any, plan: CutoverPlan, import_job_id: Any
) -> dict[str, object]:
    """Give every item this run created the pack the pharmacy already sells.

    Through ``catalog_service.upsert_packaging``, which owns packaging, price
    history and the provenance row - not through inserts here. A second
    implementation of packaging is right on day one and wrong in six months.

    One level, the pack, at the file's retail price. Not a tablet level: the file
    prices the box, and splitting that price to invent a tablet price is how a
    30-tablet box gets sold at a 20-tablet price. An item whose row carries no
    price gets no pack, is counted, and is named in the report - it lands as
    catalogue and stock that cannot be sold yet.
    """
    from pharmaos_api.services import catalog_service

    empty: dict[str, object] = {
        "created_packs": 0,
        "created_without_price": 0,
        "packs_failed": [],
    }
    if import_job_id is None:
        return empty
    created = (
        await session.execute(
            text(
                "SELECT id::text AS medication_id, source_row, trade_name"
                " FROM medications WHERE import_job_id = :j AND NOT is_deleted"
            ).bindparams(j=import_job_id)
        )
    ).all()
    if not created:
        return empty
    pack_unit = (
        await session.execute(
            text("SELECT id FROM units WHERE name_en = 'Box' AND NOT is_deleted LIMIT 1")
        )
    ).scalar_one_or_none()
    by_row = {row.row: row for row in plan.stock}
    packs = 0
    without_price = 0
    failed: list[dict[str, object]] = []
    for medication_id, source_row, trade_name in created:
        source = by_row.get(source_row)
        price = source.retail_price if source is not None else None
        if price is None or price <= 0:
            without_price += 1
            continue
        if pack_unit is None:
            # The unit table is seeded by the migrations; if it is not there the
            # catalogue cannot describe any pack, and that is worth saying rather
            # than inventing a unit id.
            failed.append({"medication_id": medication_id, "reason": "no_box_unit"})
            continue
        try:
            medication = await session.get(Medication, uuid.UUID(str(medication_id)))
            await catalog_service.upsert_packaging(
                session,
                actor=actor,
                med=medication,
                levels=[
                    catalog_service.PackagingLevelIn(
                        level=1,
                        unit_id=pack_unit,
                        name_ar="علبة",
                        qty_in_parent=None,
                        selling_price=price,
                        is_sellable=True,
                        is_default_sale=True,
                    )
                ],
                price_source="import",
                commit=False,
            )
            packs += 1
        except Exception as exc:  # noqa: BLE001 - one item must not stop the cutover
            failed.append(
                {
                    "medication_id": medication_id,
                    "trade_name": trade_name,
                    "reason": str(exc)[:200],
                }
            )
    return {
        "created_packs": packs,
        "created_without_price": without_price,
        "packs_failed": failed,
    }


async def apply_cutover(
    session: Any,
    *,
    actor: Any,
    branch_id: Any,
    plan: CutoverPlan,
    import_job_id: Any = None,
    switch_date: dt.date | None = None,
    today: dt.date | None = None,
    file_name: str = "",
    raw_sha256: str = "",
    dry_run: bool = False,
) -> CutoverReport:
    """Write the plan through the existing services. The caller commits.

    One transaction on purpose: a cutover that lands half a shelf is worse than
    one that did not run, because nobody can tell which half.
    """
    switch = switch_date or pharmacy_today()
    workbook = plan.workbook
    report = CutoverReport(
        file_name=file_name,
        file_sha256=raw_sha256,
        source_system=workbook.source_system,
        exported_at=workbook.info.get("ExportedAt", ""),
        branch_id=str(branch_id),
        switch_date=switch.isoformat(),
        dry_run=dry_run,
        map_slug=workbook.map_slug,
        map_name=workbook.map_name,
        import_job_id=str(import_job_id) if import_job_id else "",
        rejected=[row.as_dict() for row in plan.rejected],
        pack_mismatches=plan.pack_mismatches,
        lot_already_on_shelf=plan.lot_already_on_shelf,
        notes=_item_notes(plan),
    )

    # Classified before it is written, by the same function the write path uses,
    # so the report's created/linked split is the split the write path will make.
    outcomes, predicted = pilot_import.classify_rows(
        plan.rows,
        CUTOVER_MAPPING,
        by_barcode=plan.by_barcode,
        by_name=plan.by_name,
        today=today,
    )
    report.items = {
        "rows_read": len(workbook.items)
        + len([row for row in workbook.rejected if row.sheet == SHEET_ITEMS]),
        "accepted": len(plan.rows),
        "rejected": len([row for row in plan.rejected if row.sheet == SHEET_ITEMS]),
        "reject_reasons": dict(sorted(predicted.reject_reasons.items())),
        "would_create": predicted.created,
        "would_link": predicted.linked,
        "without_barcode": predicted.without_barcode,
        "pack_mismatches": len(plan.pack_mismatches),
        "lots_already_on_shelf": len(plan.lot_already_on_shelf),
        "stock_lines": len([row for row in plan.stock if row.base_quantity > 0]),
        "catalogue_only_lines": len([row for row in plan.stock if row.base_quantity == 0]),
    }
    report.customers = _customer_shape(workbook)
    report.suppliers = _supplier_shape(workbook)
    report.invoices = {
        "rows_read": len(workbook.invoices)
        + len([row for row in workbook.rejected if row.sheet == SHEET_INVOICES]),
        "posted": 0,
        "outstanding_total": "0.00",
    }

    if dry_run:
        report.notes.append(
            "Dry run: nothing was written. The counts above are what the import would"
            " produce, because the dry run and the import classify rows with the same"
            " function."
        )
        report.items["stock_at_cost"] = str(quantize_money(predicted.stock_at_cost))
        report.reconciliation = plan_reconciliation(plan)
        # The money side of the plan: the totals the file declares, so the operator
        # can hold them against the pharmacy's own figures before anything is
        # written. "Would post" is said in words because nothing was posted.
        report.customers["balance_total"] = report.customers["balance_declared"]
        report.suppliers["balance_total"] = report.suppliers["balance_declared"]
        report.invoices["would_post"] = len(workbook.invoices)
        report.invoices["outstanding_total"] = str(
            quantize_money(sum((row.amount for row in workbook.invoices), Decimal("0")))
        )
        return report

    # Plan task 7.6: the periods before the switch stay in the old system, and
    # their totals land as opening balances. Nothing here invents a sale, and the
    # report says so with a number rather than a promise: the invoice count before
    # and after this run.
    invoices_before = await _invoice_count(session, branch_id=branch_id)

    totals = await pilot_import.apply_import(
        session,
        actor=actor,
        branch_id=branch_id,
        rows=plan.rows,
        mapping=CUTOVER_MAPPING,
        import_job_id=import_job_id,
        by_barcode=plan.by_barcode,
        by_name=plan.by_name,
        today=today,
    )
    report.items.update(
        {
            "created": totals.created,
            "linked": totals.linked,
            "stock_at_cost": str(totals.stock_at_cost),
            "expired_rows": totals.expired_rows,
            "expired_stock_at_cost": str(totals.expired_stock_at_cost),
            "barcode_conflicts": totals.barcode_conflicts,
            "shelf_dropped": totals.shelf_dropped,
            "items": totals.items,
        }
    )

    packs = await _create_sellable_packs(
        session, actor=actor, plan=plan, import_job_id=import_job_id
    )
    report.items["created_packs"] = packs["created_packs"]
    report.items["created_without_price"] = packs["created_without_price"]
    report.items["packs_failed"] = packs["packs_failed"]
    failed = cast("list[dict[str, object]]", packs["packs_failed"])
    if failed:
        report.notes.append(
            f"{len(failed)} created item(s) got no sellable pack: the"
            " catalogue refused the pack level, so they are catalogued and stocked but"
            " cannot be sold until someone adds it. Listed under items.packs_failed."
        )
    if packs["created_without_price"]:
        report.notes.append(
            f"{packs['created_without_price']} created item(s) name no retail price in the"
            " file, so they landed without a sellable pack: catalogue and stock, not yet"
            " something the counter can ring up."
        )

    customer_rows = [
        (row.row, {"Name": row.name, "Phone": row.phone, "Balance": row.balance})
        for row in workbook.customers
    ]
    customer_already_open = (
        await _opening_balances_posted(session, branch_id=branch_id, side="customer")
        if customer_rows
        else False
    )
    customer_draft = (
        await _opening_draft_exists(session, branch_id=branch_id, side="customer")
        if customer_rows and not customer_already_open
        else False
    )
    if customer_rows and customer_already_open:
        # Skipped rather than refused: the corrected file exists to land the rows
        # the operator fixed, and refusing the whole run would block that. The
        # count is in the report so nobody has to infer it from a balance that
        # happens to look right.
        report.customers["skipped_existing_opening_balances"] = len(customer_rows)
        report.notes.append(
            f"{len(customer_rows)} customer balance(s) were NOT posted: this branch already"
            " carries opening balances, and posting them again would double what customers"
            " owe. The stock and catalogue rows in this file were still imported."
        )
    elif customer_rows:
        balances = await pilot_import.apply_customer_opening_balances(
            session,
            actor=actor,
            branch_id=branch_id,
            rows=customer_rows,
            mapping=CUSTOMER_MAPPING,
            switch_date=switch,
            import_job_id=import_job_id,
        )
        report.customers.update(balances.as_dict())
        if customer_draft:
            report.customers["replaced_existing_draft"] = True
            report.notes.append(
                "An unapproved customer opening-balance draft already existed and this run"
                " replaced it. Nothing was double-counted: a draft never reaches the ledger."
            )

    supplier_rows = [
        (row.row, {"Name": row.name, "Phone": row.phone, "Balance": row.balance})
        for row in workbook.suppliers
    ]
    invoice_lines = [
        pilot_import.SupplierInvoiceLine(
            supplier=row.supplier,
            invoice_no=row.invoice_no,
            amount=row.amount,
            invoice_date=row.invoice_date,
            due_date=row.due_date,
            row=row.row,
        )
        for row in workbook.invoices
    ]
    supplier_already_open = (
        await _opening_balances_posted(session, branch_id=branch_id, side="supplier")
        if supplier_rows or invoice_lines
        else False
    )
    supplier_draft = (
        await _opening_draft_exists(session, branch_id=branch_id, side="supplier")
        if (supplier_rows or invoice_lines) and not supplier_already_open
        else False
    )
    if (supplier_rows or invoice_lines) and supplier_already_open:
        report.suppliers["skipped_existing_opening_balances"] = len(supplier_rows) + len(
            invoice_lines
        )
        report.notes.append(
            f"{len(supplier_rows) + len(invoice_lines)} supplier balance(s) and invoice(s)"
            " were NOT posted: this branch already carries opening supplier balances, and"
            " posting them again would double what the pharmacy owes. The stock and"
            " catalogue rows in this file were still imported."
        )
    elif supplier_rows or invoice_lines:
        debts = await pilot_import.apply_supplier_opening_balances(
            session,
            actor=actor,
            branch_id=branch_id,
            rows=supplier_rows,
            mapping=SUPPLIER_MAPPING,
            switch_date=switch,
            import_job_id=import_job_id,
            invoices=invoice_lines,
        )
        report.suppliers.update(debts.as_dict())
        if supplier_draft:
            report.suppliers["replaced_existing_draft"] = True
            report.notes.append(
                "An unapproved supplier opening-balance draft already existed and this run"
                " replaced it. Nothing was double-counted: a draft never reaches the ledger."
            )
        report.invoices["posted"] = debts.invoices
        report.invoices["outstanding_total"] = str(debts.invoice_total)
        report.suppliers["declared_vs_invoiced"] = debts.declared_mismatches
        if debts.declared_mismatches:
            report.notes.append(
                f"{len(debts.declared_mismatches)} supplier(s) declare a balance that does"
                " not equal their outstanding invoices. The invoices are what was posted,"
                " because a debt with an invoice number is the one the pharmacy can pay and"
                " dispute; the difference is listed under declared_vs_invoiced."
            )

    # THE BRANCH'S OWN THREE FIGURES (plan ٥.١٤). Cash, stock and capital name no party and post no
    # ledger entry, so they are recorded as DRAFTS and not approved here: a figure nobody signed is
    # not a fact, and the opening-balances screen is where the owner signs it - the same screen that
    # refuses a capital figure which disagrees with cash + stock + customers - suppliers. Recording
    # them at all is the point; a handover that dropped them left the branch believing it had stated
    # its position when it had stated only what its customers and distributors owed.
    operational = [row for row in workbook.balances if row.side in ("cash", "stock", "capital")]
    if operational:
        recorded = await _record_operational_openings(
            session,
            actor=actor,
            branch_id=branch_id,
            rows=operational,
            switch_date=switch,
            currency_code=report_currency(workbook),
        )
        report.opening_balances.update(recorded)
        if recorded.get("skipped_existing"):
            report.notes.append(
                f"{recorded['skipped_existing']} operational opening balance(s) were NOT"
                " recorded: this branch already carries a figure on that side, and a second"
                " claim beside a signed one is the defect the opening-balances screen exists"
                " to prevent."
            )
    invoices_after = await _invoice_count(session, branch_id=branch_id)
    report.history = {
        "prior_periods": "stay in the old system; their totals land as opening balances",
        "invoices_before": invoices_before,
        "invoices_after": invoices_after,
        "invoices_created_by_this_run": invoices_after - invoices_before,
        "opening_balances_only": invoices_after == invoices_before,
    }
    if invoices_after != invoices_before:
        report.notes.append(
            f"{invoices_after - invoices_before} invoice(s) appeared during this import."
            " A cutover writes opening balances, never sales: if this number is not zero"
            " something other than the importer wrote to the sales table."
        )

    # Plan task 7.4: reconcile at the batch, not the item, level - and put the
    # answer in the report the sign-off reads.
    report.reconciliation = await reconcile_batches(session, plan=plan, branch_id=branch_id)
    reconciliation = report.reconciliation
    cost_sides = cast("dict[str, object]", reconciliation.get("cost", {}))
    file_cost = str(cost_sides.get("file", "0"))
    shelf_cost = str(cost_sides.get("shelf", "0"))
    if file_cost != shelf_cost:
        report.notes.append(
            f"The shelf holds {shelf_cost} EGP at cost for the lots in this file and the"
            f" file says {file_cost} EGP. Every line where they differ is listed under"
            " reconciliation.mismatched / reconciliation.missing_from_shelf, by row."
        )

    attribution = await _attribute_lots(session, actor=actor, plan=plan, branch_id=branch_id)
    report.items["lots_attributed_to_supplier"] = attribution["lots_attributed"]
    if attribution["suppliers_created"]:
        report.notes.append(
            f"{attribution['suppliers_created']} distributor(s) named on the Items sheet were"
            " created: a lot on the shelf that names no distributor cannot be returned to"
            " one, and the first weeks after a switch are when expired stock goes back."
        )

    report.notes.append(
        "Not validated against a real pharmacy export: this run is proof that the path"
        " works on the format as written, not that a real export will fit it. Known"
        " limit, with the reason recorded in DECISIONS.md."
    )
    return report


def report_currency(workbook: WorkbookRows) -> str:
    """The currency the file states, defaulting to the pilot's own."""
    return (workbook.info.get("Currency") or "EGP").strip() or "EGP"


async def _record_operational_openings(
    session: Any,
    *,
    actor: Any,
    branch_id: Any,
    rows: list[Any],
    switch_date: Any,
    currency_code: str,
) -> dict[str, object]:
    """Record cash, stock and capital as DRAFTS on the branch, one per side.

    Through `opening_balance_service.save_draft`, which owns the rules: one figure per operational
    side, no party on it, and a capital figure that has to equal the operational balances before it
    can be approved. A side the branch has already stated is skipped rather than replaced - the file
    is a handover, not an edit of a signed position.
    """
    from pharmaos_api.services import opening_balance_service
    from pharmaos_api.services.opening_balance_service import OpeningLine

    recorded: list[str] = []
    skipped: list[str] = []
    for row in rows:
        state = await opening_balance_service.get_state(session, branch_id=branch_id)
        current = next((s for s in state["sides"] if s["side"] == row.side), None)
        if current is not None and current.get("state") in {"draft", "approved", "locked"}:
            skipped.append(row.side)
            continue
        amount = row.amount if row.amount is not None else Decimal("0.00")
        await opening_balance_service.save_draft(
            session,
            actor=actor,
            branch_id=branch_id,
            side=row.side,
            lines=[OpeningLine(party_id=None, amount=amount)],
            switch_date=switch_date,
            currency_code=currency_code,
            note=row.note or "carried in from the cutover workbook",
        )
        recorded.append(row.side)
    return {"recorded": recorded, "skipped_existing": len(skipped), "skipped": skipped}


async def _shelf_batches(
    session: Any, *, branch_id: Any, name_keys: list[str]
) -> dict[tuple[str, str, str], dict[str, object]]:
    """Every lot on this branch for the items this file names, keyed as the file names it."""
    if not name_keys:
        return {}
    # A real shelf is 20,000-40,000 lots, and one IN list of that length is a
    # statement the driver refuses or the planner abandons. Chunked, so the size of
    # a pharmacy's file cannot decide whether the reconciliation runs.
    shelf: dict[tuple[str, str, str], dict[str, object]] = {}
    for start in range(0, len(name_keys), _RECONCILE_CHUNK):
        chunk = name_keys[start : start + _RECONCILE_CHUNK]
        statement = text(
            "SELECT m.name_key, b.batch_number, b.expiry_date, b.quantity, b.purchase_price,"
            "       b.supplier_id"
            " FROM medication_batches b"
            " JOIN medications m ON m.id = b.medication_id"
            " WHERE b.branch_id = :br AND NOT b.is_deleted AND m.name_key IN :keys"
        ).bindparams(bindparam("keys", expanding=True))
        rows = (
            (await session.execute(statement.bindparams(br=branch_id, keys=chunk))).mappings().all()
        )
        for row in rows:
            key = (str(row["name_key"]), str(row["batch_number"]), str(row["expiry_date"]))
            shelf[key] = dict(row)
    return shelf


def _expected_lots(plan: CutoverPlan) -> list[dict[str, object]]:
    """What the file says should be on the shelf, one line per lot."""
    expected: list[dict[str, object]] = []
    for row in plan.stock:
        if row.base_quantity <= 0:
            # A zero-quantity row is the item list: it lands no lot, so there is no
            # batch to reconcile and saying so is not a difference.
            continue
        expected.append(
            {
                "row": row.row,
                "trade_name": row.trade_name,
                "name_key": medication_name_key(row.trade_name),
                "batch_number": row.batch_number,
                "expiry": row.expiry.isoformat() if row.expiry else "",
                "quantity": quantize_qty(row.base_quantity),
                "unit_cost": quantize_cost(row.base_cost or Decimal("0")),
                "supplier": row.supplier,
            }
        )
    return expected


def _lot_totals(lines: list[dict[str, object]]) -> dict[str, object]:
    quantity = sum((cast("Decimal", line["quantity"]) for line in lines), Decimal("0"))
    cost = sum(
        (
            quantize_money(cast("Decimal", line["quantity"]) * cast("Decimal", line["unit_cost"]))
            for line in lines
        ),
        Decimal("0"),
    )
    return {"batches": len(lines), "quantity": str(quantize_qty(quantity)), "cost": str(cost)}


async def reconcile_batches(
    session: Any, *, plan: CutoverPlan, branch_id: Any
) -> dict[str, object]:
    """Batch by batch: what the file says against what the shelf holds (plan 7.4).

    An item-level total is not this check and cannot stand in for it: three lots of
    one medicine at the wrong expiries, or one lot at double the cost and another
    at half, sum to the right quantity and the right money while the shelf is
    wrong. So every expected lot is named with its batch number, its expiry, its
    quantity and its unit cost, and read back from the shelf. What does not match
    is listed with both numbers; what matches is counted, and a sample is kept so
    the report can be read without opening the database.
    """
    expected = _expected_lots(plan)
    file_totals = _lot_totals(expected)
    if not expected:
        return {
            "mode": "written",
            "batches": {"file": 0, "shelf": 0},
            "quantity": {"file": "0", "shelf": "0"},
            "cost": {"file": "0.00", "shelf": "0.00"},
            "matched": 0,
            "mismatched": [],
            "missing_from_shelf": [],
            "expiry_buckets": {},
            "note": "The file carries no lot with stock, so there is no batch to reconcile.",
        }

    name_keys = sorted({cast("str", line["name_key"]) for line in expected})
    shelf = await _shelf_batches(session, branch_id=branch_id, name_keys=name_keys)

    matched = 0
    mismatched: list[dict[str, object]] = []
    missing: list[dict[str, object]] = []
    sample: list[dict[str, object]] = []
    shelf_totals = {"batches": 0, "quantity": Decimal("0"), "cost": Decimal("0")}
    buckets: dict[str, dict[str, int]] = {}

    for line in expected:
        key = (
            cast("str", line["name_key"]),
            cast("str", line["batch_number"]),
            cast("str", line["expiry"]),
        )
        month = cast("str", line["expiry"])[:7]
        bucket = buckets.setdefault(month, {"file": 0, "shelf": 0})
        bucket["file"] += 1
        row = shelf.get(key)
        if row is None:
            missing.append(
                {
                    "row": line["row"],
                    "trade_name": line["trade_name"],
                    "batch_number": line["batch_number"],
                    "expiry": line["expiry"],
                    "file_quantity": str(line["quantity"]),
                    "file_cost": str(
                        quantize_money(
                            cast("Decimal", line["quantity"]) * cast("Decimal", line["unit_cost"])
                        )
                    ),
                    "reason": "no lot with this batch number and expiry is on the shelf",
                }
            )
            continue
        shelf_quantity = quantize_qty(Decimal(str(row["quantity"])))
        shelf_unit_cost = quantize_cost(Decimal(str(row["purchase_price"])))
        bucket["shelf"] += 1
        shelf_totals["batches"] = cast("int", shelf_totals["batches"]) + 1
        shelf_totals["quantity"] = cast("Decimal", shelf_totals["quantity"]) + shelf_quantity
        shelf_totals["cost"] = cast("Decimal", shelf_totals["cost"]) + quantize_money(
            shelf_quantity * shelf_unit_cost
        )
        differences = []
        if shelf_quantity != cast("Decimal", line["quantity"]):
            differences.append("quantity")
        if shelf_unit_cost != cast("Decimal", line["unit_cost"]):
            differences.append("unit_cost")
        if differences:
            mismatched.append(
                {
                    "row": line["row"],
                    "trade_name": line["trade_name"],
                    "batch_number": line["batch_number"],
                    "expiry": line["expiry"],
                    "difference": differences,
                    "file_quantity": str(line["quantity"]),
                    "shelf_quantity": str(shelf_quantity),
                    "file_unit_cost": str(line["unit_cost"]),
                    "shelf_unit_cost": str(shelf_unit_cost),
                }
            )
        else:
            matched += 1
            if len(sample) < 20:
                sample.append(
                    {
                        "row": line["row"],
                        "trade_name": line["trade_name"],
                        "batch_number": line["batch_number"],
                        "expiry": line["expiry"],
                        "quantity": str(shelf_quantity),
                        "unit_cost": str(shelf_unit_cost),
                    }
                )

    file_cost = Decimal(str(file_totals["cost"]))
    shelf_cost = quantize_money(cast("Decimal", shelf_totals["cost"]))
    return {
        "mode": "written",
        "batches": {"file": file_totals["batches"], "shelf": shelf_totals["batches"]},
        "quantity": {
            "file": file_totals["quantity"],
            "shelf": str(quantize_qty(cast("Decimal", shelf_totals["quantity"]))),
        },
        "cost": {"file": file_totals["cost"], "shelf": str(shelf_cost)},
        "difference": str(quantize_money(file_cost - shelf_cost)),
        "matched": matched,
        "mismatched": mismatched,
        "missing_from_shelf": missing,
        "matched_sample": sample,
        "expiry_buckets": dict(sorted(buckets.items())),
    }


def plan_reconciliation(plan: CutoverPlan) -> dict[str, object]:
    """The same totals from the file alone, for a dry run that writes nothing."""
    expected = _expected_lots(plan)
    totals = _lot_totals(expected)
    buckets: dict[str, int] = {}
    for line in expected:
        month = cast("str", line["expiry"])[:7]
        buckets[month] = buckets.get(month, 0) + 1
    return {
        "mode": "dry_run",
        "batches": {"file": totals["batches"], "shelf": 0},
        "quantity": {"file": totals["quantity"], "shelf": "0"},
        "cost": {"file": totals["cost"], "shelf": "0.00"},
        "expiry_buckets": dict(sorted(buckets.items())),
        "note": (
            "Dry run: nothing was written, so there is no shelf to compare against."
            " These are the lots the import would create, by expiry month."
        ),
    }


async def _attribute_lots(
    session: Any, *, actor: Any, plan: CutoverPlan, branch_id: Any
) -> dict[str, object]:
    """Record on each imported lot whose goods it is (plan task 7.7).

    A purchase return lowers the payable of the distributor who delivered the lot,
    and purchase_return_service refuses a lot with no supplier recorded - rightly,
    because a return moves money against a named party. The old system's file names
    the distributor per lot; without this step the goods are on the shelf and
    cannot be handed back to anyone, which is exactly what happens in the first
    weeks after a switch when expired stock goes back.
    """
    created: set[str] = set()
    resolved: dict[str, object] = {}
    attributed = 0
    for row in plan.stock:
        if row.base_quantity <= 0 or not row.supplier or row.expiry is None:
            continue
        name = row.supplier[:200]
        supplier_id = resolved.get(name)
        if supplier_id is None:
            supplier_id = (
                await session.execute(
                    text(
                        "SELECT id FROM suppliers WHERE name = :n AND NOT is_deleted LIMIT 1"
                    ).bindparams(n=name)
                )
            ).scalar_one_or_none()
            if supplier_id is None:
                supplier = Supplier(name=name, is_active=True)
                session.add(supplier)
                await session.flush()
                supplier_id = supplier.id
                created.add(name)
            resolved[name] = supplier_id
        result = await session.execute(
            text(
                "UPDATE medication_batches b"
                " SET supplier_id = :s, updated_by = :u, updated_at = NOW()"
                " FROM medications m"
                " WHERE m.id = b.medication_id AND b.branch_id = :br"
                "   AND m.name_key = :k AND b.batch_number = :bn AND b.expiry_date = :e"
                "   AND b.supplier_id IS NULL"
            ).bindparams(
                s=supplier_id,
                u=getattr(actor, "id", None),
                br=branch_id,
                k=medication_name_key(row.trade_name),
                bn=row.batch_number,
                e=row.expiry,
            )
        )
        attributed += int(getattr(result, "rowcount", 0) or 0)
    return {
        "lots_attributed": attributed,
        "suppliers_created": len(created),
        "suppliers": sorted(created),
    }


async def _invoice_count(session: Any, *, branch_id: Any) -> int:
    return int(
        (
            await session.execute(
                text("SELECT count(*) FROM invoices WHERE branch_id = :b").bindparams(b=branch_id)
            )
        ).scalar_one()
    )


def _customer_shape(workbook: WorkbookRows) -> dict[str, object]:
    declared = sum(
        (row.balance for row in workbook.customers if row.balance is not None), Decimal("0")
    )
    return {
        "rows_read": len(workbook.customers)
        + len([row for row in workbook.rejected if row.sheet == SHEET_CUSTOMERS]),
        "rejected": len([row for row in workbook.rejected if row.sheet == SHEET_CUSTOMERS]),
        "unanswered": len([row for row in workbook.customers if row.balance is None]),
        # What the FILE says they owe, whether or not this run posts it. A dry run
        # needs this number: the pharmacist compares it with their own total before
        # anything is written, which is the whole point of running the plan first.
        "balance_declared": str(quantize_money(declared)),
    }


def _supplier_shape(workbook: WorkbookRows) -> dict[str, object]:
    declared = sum(
        (row.balance for row in workbook.suppliers if row.balance is not None), Decimal("0")
    )
    return {
        "rows_read": len(workbook.suppliers)
        + len([row for row in workbook.rejected if row.sheet == SHEET_SUPPLIERS]),
        "rejected": len([row for row in workbook.rejected if row.sheet == SHEET_SUPPLIERS]),
        "unanswered": len([row for row in workbook.suppliers if row.balance is None]),
        "balance_declared": str(quantize_money(declared)),
    }


def summarise(report: CutoverReport) -> str:
    """A one-screen account for the person who ran it."""
    items = report.items
    lines = [
        f"{report.file_name} ({report.source_system or 'unknown source system'},"
        f" exported {report.exported_at or 'undated'}) -> branch {report.branch_id},"
        f" switch date {report.switch_date}{' [dry run]' if report.dry_run else ''}",
        f"  items: {items.get('accepted', 0)} accepted, {items.get('rejected', 0)} rejected,"
        f" {items.get('created', items.get('would_create', 0))} created,"
        f" {items.get('linked', items.get('would_link', 0))} linked,"
        f" {items.get('without_barcode', 0)} without barcode",
        f"  stock: {items.get('stock_lines', 0)} lot line(s) at cost"
        f" {items.get('stock_at_cost', '0')} EGP",
        f"  customers: {report.customers.get('rows_read', 0)} row(s), balance"
        f" {report.customers.get('balance_total', '0')} EGP",
        f"  suppliers: {report.suppliers.get('rows_read', 0)} row(s), debt"
        f" {report.suppliers.get('balance_total', '0')} EGP,"
        f" {report.invoices.get('posted', report.invoices.get('would_post', 0))} invoice(s)",
    ]
    reconciliation = report.reconciliation or {}
    if reconciliation:
        cost = cast("dict[str, object]", reconciliation.get("cost", {}))
        quantity = cast("dict[str, object]", reconciliation.get("quantity", {}))
        batches = cast("dict[str, object]", reconciliation.get("batches", {}))
        lines.append(
            f"  batches: {batches.get('file', 0)} lot(s) in the file,"
            f" {batches.get('shelf', 0)} read back from the shelf; quantity"
            f" {quantity.get('file', '0')} vs {quantity.get('shelf', '0')}; cost"
            f" {cost.get('file', '0')} vs {cost.get('shelf', '0')} EGP"
            + (
                " (dry run: there is no shelf to compare against)"
                if reconciliation.get("mode") == "dry_run"
                else (
                    f" (difference {reconciliation['difference']})"
                    if reconciliation.get("difference") not in (None, "0.00", "0")
                    else " (no difference)"
                )
            )
        )
        for entry in cast("list[dict[str, object]]", reconciliation.get("mismatched", [])):
            lines.append(
                f"    batch differs at Items row {entry['row']}: {entry['batch_number']}"
                f" exp {entry['expiry']} - {', '.join(cast('list[str]', entry['difference']))}"
                f" (file {entry['file_quantity']} @ {entry['file_unit_cost']}, shelf"
                f" {entry['shelf_quantity']} @ {entry['shelf_unit_cost']})"
            )
        for entry in cast("list[dict[str, object]]", reconciliation.get("missing_from_shelf", [])):
            lines.append(
                f"    batch missing at Items row {entry['row']}: {entry['batch_number']}"
                f" exp {entry['expiry']} ({entry['file_quantity']} units) -"
                f" {entry['reason']}"
            )
    history = report.history or {}
    if history:
        lines.append(
            "  history: no sale is imported or invented"
            f" (invoices {history.get('invoices_before', 0)} before,"
            f" {history.get('invoices_after', 0)} after); prior periods stay in the old"
            " system and land as opening balances"
        )
    if report.import_job_id:
        lines.append(
            f"  import job: {report.import_job_id} - the pharmacist's sign-off is"
            f" recorded against it: import-reconcile --job {report.import_job_id}"
            " --theirs <figures.json> --sign-off --actor <username>"
        )
    if report.rejected:
        lines.append(f"  {len(report.rejected)} row(s) not imported:")
        for row in report.rejected:
            detail = f" ({row['detail']})" if row.get("detail") else ""
            lines.append(
                f"    {row['sheet']} row {row['row']}: {row['reason']}{detail}"
                f"{' - ' + str(row['name']) if row.get('name') else ''}"
            )
    for note in report.notes:
        lines.append(f"  note: {note}")
    return "\n".join(lines)


def report_json(report: CutoverReport) -> str:
    return json.dumps(report.as_dict(), ensure_ascii=False, indent=1, default=str)


__all__ = [
    "CutoverPlan",
    "CutoverReport",
    "CutoverFormatError",
    "CUTOVER_MAPPING",
    "SOURCE_SYSTEM",
    "apply_cutover",
    "file_sha256",
    "plan_cutover",
    "read_workbook",
    "report_json",
    "summarise",
]
