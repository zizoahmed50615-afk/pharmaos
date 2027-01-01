"""Medications catalog endpoints (P1-M5).

Permission tiers per the CLAUDE.md matrix:
  view = inventory.view (all roles) · add = inventory.add · edit = inventory.edit
  delete = inventory.delete. Mutations enforce CSRF; lists are paginated (<=100).
"""

import csv
import datetime as dt
import io
import uuid
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.branch_access import authorize_branch, default_branch_id, is_global
from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import ApiError, ErrorCode, success_envelope
from pharmaos_api.gs1 import Gs1ParseError, parse_gs1
from pharmaos_api.models import Medication, MedicationBarcode, MedicationPackaging, User
from pharmaos_api.money import require_whole_piastre
from pharmaos_api.responses import XlsxResponse
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import (
    audit_service,
    catalog_alternatives,
    ddi_service,
    inventory_service,
)
from pharmaos_api.services import catalog_io_service as catalog_io
from pharmaos_api.services import catalog_service as svc
from pharmaos_api.services.financial_redaction import FINANCIAL_PERMISSION
from pharmaos_api.services.workbook_sheets import items_sheet_name, missing_items_sheet_message
from pharmaos_api.timeutil import pharmacy_today
from pharmaos_api.uploads import read_capped
from pharmaos_api.validation_text import printable_text

router = APIRouter(prefix="/api/v1", tags=["catalog"])

_view = Depends(require_permission("inventory.view"))
_add = Depends(require_permission("inventory.add"))
_edit = Depends(require_permission("inventory.edit"))
_delete = Depends(require_permission("inventory.delete"))


def _med(m: Medication) -> dict[str, object]:
    return {
        "id": str(m.id),
        "trade_name": m.trade_name,
        "trade_name_ar": m.trade_name_ar,
        "scientific_name": m.scientific_name,
        "manufacturer": m.manufacturer,
        "strength": m.strength,
        "dosage_form": m.dosage_form,
        "drug_class": m.drug_class,
        "route": m.route,
        "requires_prescription": m.requires_prescription,
        "requires_serial": m.requires_serial,
        "controlled_substance": m.controlled_substance,
        "storage_conditions": m.storage_conditions,
        "eda_registration_no": m.eda_registration_no,
        "gtin": m.gtin,
        "is_medicine": m.is_medicine,
        "is_active": m.is_active,
        "provenance": _provenance(m),
    }


def _provenance(m: Medication) -> str:
    """Where this product came from, as three states rather than a nullable id.

    import_job_id is null for a product that was never imported AND for one whose
    import record has been deleted - the foreign key is SET NULL, so the link can
    be cleared without the product knowing it was ever imported. source_row is the
    file's own row number and is not cleared, which is what tells the two apart.

    Collapsing these two into "no import" would let a screen say a product was
    entered by hand when it was imported from a workbook by somebody who is no
    longer in the room. The distinction costs a sentence; the alternative costs
    the truth.
    """
    if m.import_job_id is not None:
        return "imported"
    if getattr(m, "source_row", None) is not None:
        return "imported_record_cleared"
    return "manual"


def _pkg(p: MedicationPackaging) -> dict[str, object]:
    return {
        "id": str(p.id),
        "level": p.level,
        "unit_id": str(p.unit_id),
        "name_ar": p.name_ar,
        "qty_in_parent": str(p.qty_in_parent) if p.qty_in_parent is not None else None,
        "is_sellable": p.is_sellable,
        "selling_price": str(p.selling_price),
        "is_default_sale": p.is_default_sale,
        "price_source": p.price_source,
        # What the figure above IS. A derived allocation is arithmetic over the
        # registered pack price and is never a price the authority set.
        "price_kind": p.price_kind,
        "content_source": p.content_source,
        "single_level_reason": p.single_level_reason,
        "derived_from_packaging_id": (
            str(p.derived_from_packaging_id) if p.derived_from_packaging_id else None
        ),
    }


def _bc(b: MedicationBarcode) -> dict[str, object]:
    return {
        "id": str(b.id),
        "barcode": b.barcode,
        "barcode_type": b.barcode_type,
        "packaging_id": str(b.packaging_id) if b.packaging_id else None,
        "is_primary": b.is_primary,
    }


class MedicationIn(BaseModel):
    trade_name: str = Field(min_length=1, max_length=255)
    trade_name_ar: str | None = Field(default=None, max_length=255)
    scientific_name: str | None = Field(default=None, max_length=255)
    manufacturer: str | None = Field(default=None, max_length=255)
    strength: str | None = Field(default=None, max_length=50)
    dosage_form: str | None = Field(default=None, max_length=50)
    drug_class: str | None = Field(default=None, max_length=100)
    route: str | None = Field(default=None, max_length=50)
    requires_prescription: bool = False
    controlled_substance: bool = False
    # required / not_required / unknown. Defaults to unknown, which is NOT "no": a
    # medicine whose serial requirement nobody has stated is not treated as one that
    # needs no serial.
    requires_serial: Literal["required", "not_required", "unknown"] = "unknown"
    storage_conditions: str | None = Field(default=None, max_length=100)
    eda_registration_no: str | None = Field(default=None, max_length=50)
    gtin: str | None = Field(default=None, min_length=14, max_length=14)
    is_medicine: bool = True
    is_active: bool = True
    # ONE ACTION MAKES A SELLABLE PRODUCT. A product with no packaging level cannot be sold (the
    # till says «لم تُعدّ مستويات تغليف لهذا الدواء») and a product with no barcode cannot be
    # scanned; both used to be a second and third request from another screen, so a pharmacy that
    # stopped after the create held a product it could not sell and only found out at the counter.
    # Optional, so every existing caller keeps working, and when present all three rows land in
    # this request's one transaction or none of them does. NEVER a batch: stock is a delivery
    # somebody received, and a product form that invented quantity would be a fiction the
    # stock-take has to find months later.
    packaging: "PackagingLevelBody | None" = None
    barcode: str | None = Field(default=None, min_length=6, max_length=64)

    @field_validator("trade_name", "trade_name_ar")
    @classmethod
    def _printed_product_name(cls, value: str | None) -> str | None:
        """The item line on a receipt is this name."""
        return printable_text(value)


class MedicationPatch(BaseModel):
    trade_name: str | None = Field(default=None, min_length=1, max_length=255)
    trade_name_ar: str | None = Field(default=None, max_length=255)
    scientific_name: str | None = Field(default=None, max_length=255)
    manufacturer: str | None = Field(default=None, max_length=255)
    strength: str | None = Field(default=None, max_length=50)
    dosage_form: str | None = Field(default=None, max_length=50)
    drug_class: str | None = Field(default=None, max_length=100)
    route: str | None = Field(default=None, max_length=50)
    requires_prescription: bool | None = None
    controlled_substance: bool | None = None
    storage_conditions: str | None = Field(default=None, max_length=100)
    eda_registration_no: str | None = Field(default=None, max_length=50)
    gtin: str | None = Field(default=None, min_length=14, max_length=14)
    is_medicine: bool | None = None
    is_active: bool | None = None

    @field_validator("trade_name", "trade_name_ar")
    @classmethod
    def _printed_product_name(cls, value: str | None) -> str | None:
        """The item line on a receipt is this name."""
        return printable_text(value)


class PackagingLevelBody(BaseModel):
    level: int = Field(ge=1, le=3)
    unit_id: uuid.UUID
    name_ar: str = Field(min_length=1, max_length=50)
    qty_in_parent: Decimal | None = Field(default=None, gt=0)
    selling_price: Decimal = Field(ge=0, le=Decimal("1000000"))
    is_sellable: bool = True
    is_default_sale: bool = False

    @field_validator("selling_price")
    @classmethod
    def _whole_piastre_price(cls, value: Decimal) -> Decimal:
        """A shelf price is a whole number of piastres (docs/money-rounding.md).

        The column is NUMERIC(12,2), so a sub-piastre price would be rounded on
        insert without telling anyone. Refuse it here, where the person who typed
        it can fix it.
        """
        return require_whole_piastre(value, field="selling_price")  # type: ignore[return-value]

    @field_validator("name_ar")
    @classmethod
    def _printed_pack_label(cls, value: str) -> str:
        """The unit label prints next to the quantity ("2 x علبة")."""
        return printable_text(value)  # type: ignore[return-value]


class PackagingIn(BaseModel):
    levels: list[PackagingLevelBody] = Field(min_length=1, max_length=3)
    price_source: str = Field(default="manual", pattern="^(manual|seed|import|provider)$")


class BarcodeIn(BaseModel):
    barcode: str = Field(min_length=6, max_length=64)
    barcode_type: str = Field(default="EAN13", pattern="^(EAN13|GS1_DATAMATRIX|CODE128)$")
    packaging_id: uuid.UUID | None = None
    is_primary: bool = False


# MedicationIn names PackagingLevelBody before it is defined, so the reference is resolved here,
# once, at import - the two models are one contract ("create a product and its first level").
MedicationIn.model_rebuild()


class MedicationIngredientsIn(BaseModel):
    ingredient_ids: list[str] = Field(default_factory=list, max_length=20)


class MedicationData(BaseModel):
    """A product as the catalog screens draw it.

    `provenance` is a three-state string rather than a nullable id on purpose: "imported",
    "imported_record_cleared" and "manual" are different facts, and collapsing them would
    let a screen say a product was entered by hand when it came in from a workbook by
    somebody who is no longer in the room.
    """

    id: str
    trade_name: str
    trade_name_ar: str | None
    scientific_name: str | None
    manufacturer: str | None
    strength: str | None
    dosage_form: str | None
    drug_class: str | None
    route: str | None
    requires_prescription: bool
    controlled_substance: bool
    requires_serial: str
    storage_conditions: str | None
    eda_registration_no: str | None
    gtin: str | None
    is_medicine: bool
    is_active: bool
    provenance: str


class MedicationRowData(MedicationData):
    """A catalogue row: the product plus this branch's stock, its default price and its
    primary barcode.

    All three are nullable and none of them is absent: a product with no price recorded and a
    product priced at zero are different facts, and the list is the screen a pharmacist scans
    to see which of the two they are looking at.
    """

    on_hand: str
    selling_price: str | None
    primary_barcode: str | None
    #: The level the price belongs to, so the sheet's price cell can write a new version against it.
    selling_packaging_id: str | None
    #: This branch's shelf slot, or null when none is recorded. A column with no field
    #: behind it draws a capability the API does not have, which is why this field and
    #: the column landed in one change.
    shelf_location: str | None
    #: Whether this product has ever been received at this branch, and the negative of it spelled
    #: out for the screen: a product with no batch row and no cache row is NEW, not empty, and the
    #: row says so in words instead of printing a zero that reads like sold-out stock. Both are
    #: null when no branch resolved, because then the question was never asked.
    received: bool | None = None
    never_received: bool | None = None


class ArabicCoverageData(BaseModel):
    """How much of the filtered catalogue has an Arabic name, so the footer cannot disagree
    with the rows it summarises."""

    with_name: int
    without_name: int


class MedicationPageMetaData(BaseModel):
    page: int
    total: int
    per_page: int
    arabic: ArabicCoverageData
    # Which order this page was actually returned in, and whether the caller's
    # request for one was honoured. A screen that shows a sort control has to be
    # able to say why it is off, and "the API ignored it" is not something a page
    # can tell from the rows it received.
    sort: Literal["name", "manufacturer", "on_hand", "selling_price"]
    direction: Literal["asc", "desc"]
    sort_applied: bool


class MedicationPackagingData(BaseModel):
    """One pack level, with what its price IS and why it has the levels it has.

    `_pkg` has produced these five fields since the derived-price work (20261223001400) and this
    model declared none of them, so the medication detail screen could not say whether a price was
    set by the authority for the pack or derived from it, how many smallest units a pack holds,
    or why a product carries a single level. response_model_keys named all five; they are the
    fields the pack-factor work reads, which is why their absence was a real gap, not tidiness.
    """

    id: str
    level: int
    unit_id: str
    name_ar: str | None
    qty_in_parent: str | None
    is_sellable: bool
    selling_price: str
    is_default_sale: bool
    price_source: str
    #: `registered_pack` (a price the authority set) or `derived_allocation` (arithmetic over that
    #: price, never a price of its own - EDA 480/2026 Art. 14 makes selling at one a violation).
    price_kind: str
    #: Where the number came from: a person stated it, or it was read out of a product name.
    content_source: str | None
    #: Why a product has only one level - the figure that stops a dead unit column looking working.
    single_level_reason: str | None
    derived_from_packaging_id: str | None


class MedicationBarcodeData(BaseModel):
    id: str
    barcode: str
    barcode_type: str
    packaging_id: str | None
    is_primary: bool


class MedicationIngredientLinkData(BaseModel):
    """One active-ingredient link, with the provenance the editor badge needs.

    `review_basis` and `review_verified` travel with the row so a pharmacist's own choice can be
    told apart from a token match made on catalog save - the difference between "somebody
    decided this" and "a machine guessed it".
    """

    ingredient_id: str
    name: str
    mapping_status: str
    mapping_source: str
    review_basis: str
    review_verified: bool


class MedicationDetailData(MedicationData):
    packaging: list[MedicationPackagingData]
    barcodes: list[MedicationBarcodeData]
    ingredients: list[MedicationIngredientLinkData]


class MedicationDeletedData(BaseModel):
    deleted: bool


class MedicationRowListOut(BaseModel):
    success: Literal[True]
    data: list[MedicationRowData]
    meta: MedicationPageMetaData


class MedicationOut(BaseModel):
    success: Literal[True]
    data: MedicationData


class MedicationDetailOut(BaseModel):
    success: Literal[True]
    data: MedicationDetailData


class MedicationPackagingListOut(BaseModel):
    success: Literal[True]
    data: list[MedicationPackagingData]


class MedicationBarcodeOut(BaseModel):
    success: Literal[True]
    data: MedicationBarcodeData


class MedicationIngredientLinkListOut(BaseModel):
    success: Literal[True]
    data: list[MedicationIngredientLinkData]


class MedicationDeletedOut(BaseModel):
    success: Literal[True]
    data: MedicationDeletedData


@router.get("/medications", response_model=MedicationRowListOut)
async def list_medications(
    search: str | None = Query(default=None, max_length=120),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=svc.MAX_PAGE_SIZE),
    sort: Literal["name", "manufacturer", "on_hand", "selling_price"] = Query(
        default=svc.DEFAULT_SORT
    ),
    direction: Literal["asc", "desc"] = Query(default="asc"),
    branch_id: uuid.UUID | None = Query(default=None),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _view,
) -> dict[str, object]:
    """The catalogue, with this branch's stock, default price and primary barcode.

    `branch_id` is optional and defaults to the caller's branch
    (`branch_access.default_branch_id`), because "how many do we have" is always
    a question about one branch: a stock column that summed every branch would
    answer a question nobody at a counter asks. A caller who names a branch they
    are not a member of is refused by the same rule as every other branch read.

    The overlay is four statements for a whole page - rows, stock, price, barcode
    - whatever the page size, and none of them when no branch resolves.

    `sort` orders the unfiltered catalogue by one of the columns the screen
    shows. It is deliberately inert while a search is present: the search's own
    layered ranking is the order that makes the result useful, and `meta`
    reports `sort_applied: false` so the page can say why its sort control is
    off instead of drawing one that does nothing.
    """
    if branch_id is not None:
        await authorize_branch(session, actor, branch_id)
    else:
        branch_id = await default_branch_id(session, actor)

    meds, total = await svc.list_medications(
        session,
        search=search,
        skip=skip,
        limit=limit,
        sort=sort,
        direction=direction,
        branch_id=branch_id,
    )
    rows = [_med(m) for m in meds]
    if branch_id is not None and meds:
        ids = [m.id for m in meds]
        stock = await inventory_service.get_sellable_stock_map(
            session, branch_id=branch_id, medication_ids=ids
        )
        facts = await svc.sale_facts_map(session, medication_ids=ids)
        shelf = await svc.shelf_map(session, branch_id=branch_id, medication_ids=ids)
        received = await inventory_service.received_medication_ids(
            session, branch_id=branch_id, medication_ids=ids
        )
        rows = svc.with_sale_facts(rows, stock=stock, facts=facts, shelf=shelf, received=received)
    # The same filter the rows came from, so the footer cannot disagree with the
    # table: how many of what is being shown carry an Arabic name, and how many
    # do not. An absence rendered as nothing is the quietest way to lose a fact.
    with_arabic, without_arabic = await svc.arabic_coverage(session, search=search, limit=limit)
    return success_envelope(
        rows,
        meta={
            "page": skip // limit + 1,
            "total": total,
            "per_page": limit,
            "arabic": {"with_name": with_arabic, "without_name": without_arabic},
            "sort": sort,
            "direction": direction,
            "sort_applied": search is None,
        },
    )


@router.post("/medications", response_model=MedicationOut)
async def create_medication(
    body: MedicationIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _add,
) -> dict[str, object]:
    enforce_csrf(request)
    # The packaging and the barcode are this route's own fields, not columns of `medications`:
    # they are written below, through the same services the editor uses, inside this request's
    # transaction. `exclude` keeps them out of the column writer.
    med = await svc.create_medication(
        session,
        actor=actor,
        values=body.model_dump(exclude={"packaging", "barcode"}),
    )
    if body.packaging is not None:
        await svc.upsert_packaging(
            session,
            actor=actor,
            med=med,
            levels=[
                svc.PackagingLevelIn(
                    level=body.packaging.level,
                    unit_id=body.packaging.unit_id,
                    name_ar=body.packaging.name_ar,
                    qty_in_parent=body.packaging.qty_in_parent,
                    selling_price=body.packaging.selling_price,
                    is_sellable=body.packaging.is_sellable,
                    is_default_sale=body.packaging.is_default_sale,
                )
            ],
            price_source="manual",
        )
    if body.barcode is not None:
        # The barcode is attached to the level the till will sell by default, so a scan resolves
        # to the price the pharmacist typed rather than to nothing. With no level asked for, the
        # barcode still lands, attached to no level: a product can be created bare and completed
        # later, and refusing the barcode would lose what the pharmacist read off the box.
        levels = await svc.get_packaging(session, med.id)
        default_level = next(
            (x for x in levels if x.is_default_sale), levels[0] if levels else None
        )
        await svc.add_barcode(
            session,
            actor=actor,
            med=med,
            barcode=body.barcode,
            barcode_type="EAN13",
            packaging_id=default_level.id if default_level is not None else None,
            is_primary=True,
        )
    return success_envelope(_med(med))


@router.get("/medications/{medication_id}", response_model=MedicationDetailOut)
async def get_medication(
    medication_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    med = await svc.get_medication(session, medication_id)
    packaging = await svc.get_packaging(session, medication_id)
    barcodes = await svc.get_barcodes(session, medication_id)
    ingredients = await ddi_service.list_medication_ingredients(session, medication_id)
    return success_envelope(
        {
            **_med(med),
            "packaging": [_pkg(p) for p in packaging],
            "barcodes": [_bc(b) for b in barcodes],
            "ingredients": ingredients,
        }
    )


@router.put(
    "/medications/{medication_id}/ingredients", response_model=MedicationIngredientLinkListOut
)
async def put_medication_ingredients(
    medication_id: uuid.UUID,
    body: MedicationIngredientsIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _edit,
) -> dict[str, object]:
    enforce_csrf(request)
    await svc.get_medication(session, medication_id)
    ingredients = await ddi_service.set_medication_ingredients(
        session,
        medication_id=medication_id,
        ingredient_ids=body.ingredient_ids,
        actor_id=actor.id,
    )
    return success_envelope(ingredients)


@router.patch("/medications/{medication_id}", response_model=MedicationOut)
async def update_medication(
    medication_id: uuid.UUID,
    body: MedicationPatch,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _edit,
) -> dict[str, object]:
    enforce_csrf(request)
    med = await svc.get_medication(session, medication_id)
    med = await svc.update_medication(session, actor=actor, med=med, values=body.model_dump())
    return success_envelope(_med(med))


@router.delete("/medications/{medication_id}", response_model=MedicationDeletedOut)
async def delete_medication(
    medication_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _delete,
) -> dict[str, object]:
    enforce_csrf(request)
    med = await svc.get_medication(session, medication_id)
    await svc.soft_delete_medication(session, actor=actor, med=med)
    return success_envelope({"deleted": True})


@router.put("/medications/{medication_id}/packaging", response_model=MedicationPackagingListOut)
async def put_packaging(
    medication_id: uuid.UUID,
    body: PackagingIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _edit,
) -> dict[str, object]:
    enforce_csrf(request)
    # A CATALOG PRICE IS CHAIN-WIDE AND THIS ROUTE HAS NO BRANCH SCOPE (27 Dec 2026). A
    # branch_manager holds inventory.edit, so a manager who is a member of ONE branch could
    # reprice the whole
    # pharmacy: measured, they set 300.00 through this route and branch B - which they cannot even
    # read - sold at 300.00. The catalogue has no branch column, so the honest fix is not a filter
    # that would pretend to scope it: changing a chain-wide price is an owner-level action, the same
    # rule config.py:403 already applies to opening a branch. A branch-scoped price is a feature
    # nobody has built, and until it exists this route refuses rather than lies.
    if not is_global(actor):
        raise ApiError(
            ErrorCode.PERMISSION_DENIED,
            403,
            message=(
                "Prices are set for the whole pharmacy, so changing them is the owner's. "
                "Ask the owner to change this price."
            ),
        )
    med = await svc.get_medication(session, medication_id)
    levels = [
        svc.PackagingLevelIn(
            level=x.level,
            unit_id=x.unit_id,
            name_ar=x.name_ar,
            qty_in_parent=x.qty_in_parent,
            selling_price=x.selling_price,
            is_sellable=x.is_sellable,
            is_default_sale=x.is_default_sale,
        )
        for x in body.levels
    ]
    rows = await svc.upsert_packaging(
        session, actor=actor, med=med, levels=levels, price_source=body.price_source
    )
    return success_envelope([_pkg(p) for p in rows])


@router.post("/medications/{medication_id}/barcodes", response_model=MedicationBarcodeOut)
async def add_barcode(
    medication_id: uuid.UUID,
    body: BarcodeIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _edit,
) -> dict[str, object]:
    enforce_csrf(request)
    med = await svc.get_medication(session, medication_id)
    row = await svc.add_barcode(
        session,
        actor=actor,
        med=med,
        barcode=body.barcode,
        barcode_type=body.barcode_type,
        packaging_id=body.packaging_id,
        is_primary=body.is_primary,
    )
    return success_envelope(_bc(row))


@router.delete(
    "/medications/{medication_id}/barcodes/{barcode_id}", response_model=MedicationDeletedOut
)
async def delete_barcode(
    medication_id: uuid.UUID,
    barcode_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _edit,
) -> dict[str, object]:
    enforce_csrf(request)
    med = await svc.get_medication(session, medication_id)
    await svc.remove_barcode(session, actor=actor, med=med, barcode_id=barcode_id)
    return success_envelope({"deleted": True})


class Gs1PackData(BaseModel):
    """What a DataMatrix scan said, and the product it resolved to if the GTIN is known.

    `medication` is null when the GTIN is unknown to this branch's catalog: a scan of a
    pack the pharmacy has never stocked is not an error, and the caller still gets the
    expiry and batch the barcode carried.
    """

    gtin: str | None
    expiry_date: str | None
    batch_number: str | None
    serial_number: str | None
    medication: MedicationData | None


class UnitData(BaseModel):
    id: str
    name_ar: str
    name_en: str | None


class DdiIngredientData(BaseModel):
    """One searchable DDI ingredient: the dataset's id and its name, nothing else."""

    ingredient_id: str
    name: str


class AlternativeSourceData(BaseModel):
    """The product the alternatives were ranked against."""

    medication_id: str
    name: str
    trade_name: str
    scientific_name: str | None
    strength: str | None
    dosage_form: str | None
    route: str | None


class AlternativeData(BaseModel):
    """One candidate. `requires_warning` and `warning` travel together: the ranking is a
    suggestion and the pharmacist decides, so a candidate whose strength or form differs
    carries the sentence that says so rather than a rank alone.

    `selling_price` is null when the pack has no price recorded, and `on_hand` is a string
    because it is a quantity out of the database, not a computed count.
    """

    medication_id: str
    name: str
    trade_name: str
    scientific_name: str | None
    strength: str | None
    dosage_form: str | None
    route: str | None
    manufacturer: str | None
    on_hand: str
    selling_price: str | None
    match: str
    requires_warning: bool
    warning: str | None
    strength_distance: float


class AlternativesData(BaseModel):
    """Ranked alternatives for one product.

    `basis` says what the ranking was built on (`ingredient`, the folded scientific name,
    or `none` when nothing was found), and it is null when the catalog could not answer at
    all. The service always answers every key here; a value that is unknown is null and
    never absent, so a client reads one shape and never branches on presence.

    `counts` stays an open mapping keyed by the match code: the vocabulary is the ranking
    module's, and the not-found path returns it empty.
    """

    source: AlternativeSourceData | None
    basis: str | None
    items: list[AlternativeData]
    counts: dict[str, int]
    note: str


class Gs1PackOut(BaseModel):
    success: Literal[True]
    data: Gs1PackData


class UnitsOut(BaseModel):
    success: Literal[True]
    data: list[UnitData]


class DdiIngredientsOut(BaseModel):
    success: Literal[True]
    data: list[DdiIngredientData]


class AlternativesOut(BaseModel):
    success: Literal[True]
    data: AlternativesData


@router.get("/catalog/medications/{medication_id}/alternatives", response_model=AlternativesOut)
async def medication_alternatives(
    medication_id: uuid.UUID,
    branch_id: uuid.UUID = Query(),
    limit: int = Query(default=5, ge=1, le=20),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """Same active ingredient, ranked by strength and dosage form, with the
    warning each candidate needs.

    The counter use: the pack in hand is out of stock, or the strength on the
    prescription is not the strength on the shelf. Items are ordered closest
    first (same strength and form, then form-only difference, then unknown
    strength, then a different strength) and every item that is not identical
    carries `requires_warning` plus the Arabic sentence to display. Nothing here
    is ever added to a sale — the pharmacist decides.
    """
    return success_envelope(
        await catalog_alternatives.alternatives(
            session, medication_id=medication_id, branch_id=branch_id, limit=limit
        )
    )


@router.get("/catalog/units", response_model=UnitsOut)
async def list_units(
    session: AsyncSession = Depends(get_session, scope="function"), _: None = _view
) -> dict[str, object]:
    from sqlalchemy import text as sql_text

    rows = (
        await session.execute(
            sql_text("SELECT id, name_ar, name_en FROM units WHERE NOT is_deleted ORDER BY name_ar")
        )
    ).all()
    return success_envelope([{"id": str(r[0]), "name_ar": r[1], "name_en": r[2]} for r in rows])


@router.get("/catalog/ddi-ingredients", response_model=DdiIngredientsOut)
async def list_ddi_ingredients(
    search: str = Query(default="", max_length=120),
    limit: int = Query(default=30, ge=1, le=100),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    items = await ddi_service.search_catalog_ddi_ingredients(session, search, limit=limit)
    return success_envelope(items)


@router.get("/catalog/parse-gs1", response_model=Gs1PackOut)
async def parse_gs1_code(
    code: str = Query(min_length=4, max_length=120),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """Parse a 2D GS1 DataMatrix scan; resolve the medication by GTIN if known."""
    try:
        pack = parse_gs1(code)
    except Gs1ParseError as exc:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message=str(exc)) from exc
    med = await svc.find_by_gtin(session, pack.gtin) if pack.gtin else None
    return success_envelope(
        {
            "gtin": pack.gtin,
            "expiry_date": pack.expiry_date.isoformat() if pack.expiry_date else None,
            "batch_number": pack.batch_number,
            "serial_number": pack.serial_number,
            "medication": _med(med) if med is not None else None,
        }
    )


# ------------------- Catalog import/export (super_admin only) -------------------
# CLAUDE.md "قالب ملف استيراد/تصدير الكاتلوج" — one file format, three entry
# points. Sensitive bulk admin action: catalog.import / catalog.export are
# granted to super_admin only (packages/shared/permissions.ts).

_io_export = Depends(require_permission("catalog.export"))
_io_import = Depends(require_permission("catalog.import"))
# Decision D53: the import file carries a purchase_price column, so a bulk
# import is a financial write on top of the catalog one.
_io_financial = Depends(require_permission(FINANCIAL_PERMISSION))


def _rows_from_xlsx_bytes(raw: bytes) -> list[dict[str, str]]:
    """Parse the ITEMS sheet, chosen by the names the setup screen tells a pharmacist to use.

    NOT "THE FIRST WORKSHEET". That was the rule until 2026-12-30, and it made the screen's own
    sentence false: it names `Items` or `Inventory_Import` as the sheet to use, while this parser
    read whatever sheet came first - so the requirement was decoration on the screen, and a
    workbook whose first sheet is a price list or a suppliers sheet was read as items with no
    complaint. The names and the preference order come from services/workbook_sheets.py, the same
    module the staged pipeline and the cutover format read, and a file carrying neither name is
    refused with the names it should have used instead of being guessed at.

    Excel datetime cells are normalized to ISO dates up front so the service never sees
    '2027-05-31 00:00:00' strings."""
    import openpyxl

    catalog_io.check_workbook_archive(raw)
    wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    sheetnames = list(wb.sheetnames)
    chosen = items_sheet_name(sheetnames)
    if chosen is None:
        wb.close()
        raise ValueError(missing_items_sheet_message(sheetnames))
    ws = wb[chosen]
    iterator = ws.iter_rows(values_only=True)
    header = [str(h).strip().lower() if h is not None else "" for h in next(iterator)]
    required = [
        c for c in catalog_io._COLUMNS if c not in catalog_io._OPTIONAL_COLUMNS
    ]  # noqa: SLF001
    missing = [c for c in required if c not in header]
    if missing:
        raise ValueError(f"missing columns: {missing}")
    idx = {
        name: header.index(name) for name in catalog_io._COLUMNS if name in header
    }  # noqa: SLF001
    rows: list[dict[str, str]] = []
    for values in iterator:
        if all(v is None or str(v).strip() == "" for v in values):
            continue
        row: dict[str, str] = {}
        for name, i in idx.items():
            if i >= len(values):
                row[name] = ""
                continue
            value = values[i]
            if isinstance(value, dt.datetime):
                value = value.date().isoformat()
            elif isinstance(value, dt.date):
                value = value.isoformat()
            row[name] = "" if value is None else str(value).strip()
        rows.append(row)
        if len(rows) > catalog_io.CATALOG_IMPORT_MAX_ROWS:  # noqa: SLF001
            raise ValueError(
                f"too many rows — the limit is {catalog_io.CATALOG_IMPORT_MAX_ROWS:,} rows per file"
            )
    wb.close()
    return rows


def _rows_from_csv_bytes(raw: bytes) -> list[dict[str, str]]:
    """CSV twin of the xlsx parser — utf-8-sig (BOM) like the catalog seeder."""
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    required = [
        c for c in catalog_io._COLUMNS if c not in catalog_io._OPTIONAL_COLUMNS
    ]  # noqa: SLF001
    missing = [c for c in required if c not in (reader.fieldnames or [])]
    if missing:
        raise ValueError(f"missing columns: {missing}")
    wanted = set(catalog_io._COLUMNS)  # noqa: SLF001
    rows: list[dict[str, str]] = []
    for raw_row in reader:
        rows.append(
            {k: (v or "").strip() for k, v in raw_row.items() if k is not None and k in wanted}
        )
        if len(rows) > catalog_io.CATALOG_IMPORT_MAX_ROWS:  # noqa: SLF001
            raise ValueError(
                f"too many rows — the limit is {catalog_io.CATALOG_IMPORT_MAX_ROWS:,} rows per file"
            )
    return rows


@router.get("/catalog/export", response_class=XlsxResponse, response_model=None)
async def export_catalog(
    branch_id: uuid.UUID | None = Query(default=None),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _io_export,
) -> Response:
    """Download the catalog as .xlsx — without branch_id it is the pure catalog
    template (batch columns empty); with branch_id every ACTIVE batch of that
    branch becomes a row (the quantities). Filenames stay ASCII: branch names
    are Arabic and must not travel in a Content-Disposition header."""
    payload, row_count = await catalog_io.export_catalog_xlsx(session, branch_id=branch_id)
    filename = f"catalog_{pharmacy_today().strftime('%Y%m%d')}"
    if branch_id is not None:
        filename += f"_{branch_id.hex[:8]}"
    filename += ".xlsx"
    await audit_service.record_independent(
        AuditAction.CATALOG_EXPORTED,
        actor=actor,
        branch_id=branch_id,
        entity_type="catalog",
        metadata={"rows": row_count, "filename": filename},
    )
    return XlsxResponse(
        content=payload,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/catalog/import-template", response_class=XlsxResponse, response_model=None)
async def get_import_template(
    _: None = _io_import,
) -> Response:
    """The empty import template: header-only sheet + Arabic instructions sheet
    (generated from the same column constant the parser validates against)."""
    return XlsxResponse(
        content=catalog_io.build_import_template_xlsx(),
        headers={"Content-Disposition": 'attachment; filename="catalog_template.xlsx"'},
    )


class CatalogImportRejectedOut(BaseModel):
    """One row the import refused. `reason` is the first reason so older readers keep working;
    `reasons` is the full list, because a row can fail several independent checks and hiding the
    rest costs the operator another round trip. `code` is set when the row passed validation and
    failed while being applied."""

    row: int
    trade_name: str | None
    reason: str
    reasons: list[str] | None = None
    code: str | None = None


class CatalogImportFlagMismatchOut(BaseModel):
    """A row asking to change a compliance flag on a medication that already exists. Reported, never
    applied: the catalog editor owns that change, and an import must not move a prescription-only
    flag behind the editor's back."""

    row: int
    trade_name: str


class CatalogImportPreviewRowOut(BaseModel):
    """What the dry run would do to one row: `create` or `update`, with `+batch` when the row also
    brings stock. `quantity` is a string because it is a decimal quantity, not a float."""

    row: int
    action: str
    trade_name: str | None
    quantity: str | None


class CatalogImportPreviewData(BaseModel):
    """The zero-write preview. `valid` is the first fifty rows the run would apply, not all of them,
    and the counts above it are the whole file - so a screen must never sum the preview to get the
    total. `requires_prescription_defaulted` counts medications created prescription-only because
    the file was silent, which is the number a pharmacist has to look at before applying."""

    branch_id: str
    #: WHICH ANSWER THIS IS, set by the server and never inferred by a caller.
    outcome: Literal["preview"] = "preview"
    dry_run: Literal[True]
    total: int
    to_create: int
    to_update: int
    batches: int
    batches_skipped: int
    quantity_total: str
    valid: list[CatalogImportPreviewRowOut]
    rejected: list[CatalogImportRejectedOut]
    requires_prescription_defaulted: int
    flag_mismatch_count: int
    flag_mismatches: list[CatalogImportFlagMismatchOut]


class CatalogImportAbortedData(BaseModel):
    """An execute that refused to write anything: one bad row aborts the whole import, because a
    partial catalog or stock import is worse than a failed one. Every count is zero because nothing
    was written, and `rejected` names every row that stopped it."""

    branch_id: str
    outcome: Literal["aborted"] = "aborted"
    dry_run: Literal[False]
    aborted: Literal[True]
    total: int
    created: int
    updated: int
    batches: int
    quantity_total: str
    rejected: list[CatalogImportRejectedOut]


class CatalogImportAppliedRowOut(BaseModel):
    """One row that was written. `row` is the spreadsheet row, so the operator can find it."""

    row: int
    trade_name: str | None


class CatalogImportAppliedData(BaseModel):
    """A committed import. `rows` is the first fifty applied rows, not all of them, and the counts
    are the whole file. `batches_skipped` is stock the file described but the run did not write -
    reported so a short shelf count is visible rather than silent."""

    branch_id: str
    outcome: Literal["applied"] = "applied"
    dry_run: Literal[False]
    aborted: Literal[False]
    total: int
    created: int
    updated: int
    batches: int
    batches_skipped: int
    quantity_total: str
    rows: list[CatalogImportAppliedRowOut]
    rejected: list[CatalogImportRejectedOut]
    requires_prescription_defaulted: int
    flag_mismatch_count: int
    flag_mismatches: list[CatalogImportFlagMismatchOut]


class CatalogImportOut(BaseModel):
    """One route, three answers, and the shape follows the call: a dry run previews
    (`CatalogImportPreviewData`), an execute either commits (`CatalogImportAppliedData`) or aborts
    having written nothing (`CatalogImportAbortedData`). The three are a union rather than one model
    of optional counts, so a caller cannot read a preview's `to_create` on a committed import and
    take it for `created`.

    WHICH ANSWER IT IS, NAMED. `outcome` is set by the server on every path - preview, applied or
    aborted - so a caller branches on one field instead of inferring the answer from `dry_run` and
    `aborted`. Those two stay, because callers that already read them are not broken by a field
    being added, but `outcome` is the field to branch on from now on. The earlier version of this
    docstring called the inference a known cost; it is now a fixed one."""

    success: Literal[True]
    data: CatalogImportPreviewData | CatalogImportAbortedData | CatalogImportAppliedData


@router.post("/catalog/import", response_model=CatalogImportOut)
async def import_catalog(
    request: Request,
    branch_id: uuid.UUID = Form(),
    dry_run: bool = Form(default=True),
    file: UploadFile = File(),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _io_import,
    _fin: None = _io_financial,
) -> dict[str, object]:
    """Bulk catalog import (.xlsx/.csv) — dry_run=true previews without
    writing; execute re-validates fully in THIS call. Matching is barcode/gtin
    exact then exact-name-or-create (never fuzzy). Caps come from
    catalog_io.CATALOG_IMPORT_MAX_BYTES / CATALOG_IMPORT_MAX_ROWS (one source of
    truth for both parsers) — never restate the numbers here.
    catalog.import + CSRF."""
    enforce_csrf(request)
    raw = await read_capped(request, file, catalog_io.CATALOG_IMPORT_MAX_BYTES)
    suffix = (file.filename or "").rsplit(".", 1)[-1].lower()
    try:
        if suffix in {"xlsx", "xlsm"}:
            rows = _rows_from_xlsx_bytes(raw)
        elif suffix == "csv":
            rows = _rows_from_csv_bytes(raw)
        else:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message="Unsupported file type — use .xlsx or .csv.",
            )
    except ApiError:
        raise
    except ValueError as e:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message=str(e)) from e
    except Exception as e:  # noqa: BLE001 — unreadable workbook, any backend error
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unreadable file.") from e
    return success_envelope(
        await catalog_io.import_catalog(
            session,
            actor=actor,
            branch_id=branch_id,
            rows=rows,
            dry_run=dry_run,
            filename=file.filename,
            # THE BYTES, SO THE IMPORT JOB CAN RECORD WHAT IT ACTUALLY READ. The job row carries
            # the file's sha256, and a hash of nothing is a claim nobody can check.
            raw_bytes=raw,
        )
    )
