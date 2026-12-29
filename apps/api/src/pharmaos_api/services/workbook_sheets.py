"""The sheet names a pharmacy's item workbook may carry, in ONE place.

THE DEFECT THIS EXISTS FOR, and it is the shape of a whole class in this tree: the setup screen told
a pharmacist the sheet must be called `Items` (`i18n.ts`, key `setup.catalog.columns`), while the
importer refused that name and wanted `Inventory_Import` (`catalog_workbook_import.py`). Two
constants already existed for the same fact - `IMPORT_SHEET` there and `SHEET_ITEMS` in
`services/cutover_format.py` - and a third decision sat in the router, which fell back to
`workbook.sheetnames[0]` when neither name was present, so any workbook at all was read as items
with no complaint.

Real workbooks in the field carry either name, so both are accepted. What is not acceptable is
two sources for the list: this module is the only one, the importer and the cutover format both
from it, and `tests/test_workbook_sheet_names.py` fails if the screen text stops naming what this
module accepts.
"""

from __future__ import annotations

from collections.abc import Sequence

#: The name this pipeline exports and reads first when a workbook carries both.
PIPELINE_ITEM_SHEET = "Inventory_Import"

#: The name the cutover export format writes - the field name real pharmacy workbooks carry.
CUTOVER_ITEM_SHEET = "Items"

#: Every sheet name an item workbook may use. Order is preference: a file carrying both is read from
#: the first match, so the pipeline's own name comes first and the cutover format's name second.
ACCEPTED_ITEM_SHEETS: tuple[str, ...] = (PIPELINE_ITEM_SHEET, CUTOVER_ITEM_SHEET)


def items_sheet_name(sheetnames: Sequence[str]) -> str | None:
    """The items sheet in this workbook, chosen by accepted name and preference order.

    ONE RULE FOR EVERY READER. The staged pipeline, the pharmacy's import route and the cutover
    format all answer "which sheet are the items in?" with this function, so a file that one of
    them accepts is a file all of them accept, and none of them falls back to "whatever sheet is
    first" - a workbook whose first sheet is a price list or a suppliers sheet would otherwise be
    read as items with no complaint.

    Returns None when the workbook carries neither accepted name; the caller refuses it with
    :func:`missing_items_sheet_message`, which is the one sentence all of them say.
    """
    return next((name for name in ACCEPTED_ITEM_SHEETS if name in sheetnames), None)


def missing_items_sheet_message(sheetnames: Sequence[str]) -> str:
    """The refusal for a workbook with no items sheet, naming what is accepted and what it has."""
    accepted = ", ".join(ACCEPTED_ITEM_SHEETS)
    present = ", ".join(sheetnames) or "(no sheets)"
    return f"No items sheet. Accepted names: {accepted}; this file has: {present}."


#: The ledger sheet the pipeline writes beside the items, when the workbook carries one.
AUDIT_SHEET = "QA_Audit"
