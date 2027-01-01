"""The day-one import: classify a pharmacy's export before anything is written.

A pharmacy switching to PharmaOS arrives with a file from the system it is
leaving. That file uses their column names, their item names and - very often -
placeholder barcodes. This module is the part that decides what each row is,
with no database and no writes, so the dry run and the live import cannot
disagree about what a row means.

THREE OUTCOMES, and the difference between the last two is the point:

  CREATE  no catalogue match, but the row is well formed - it becomes a new
          item, source=import, unverified. On a real export this is the normal
          path: the pharmacy stocks things our catalogue has never heard of.
  LINK    matched to an existing item by exact barcode, exact normalised name,
          or the operator's own mapping - and the row records which.
  REJECT  the row cannot become a valid item: no name, an expiry that cannot be
          read, a negative quantity, the same batch twice for one item.

Rejecting an unmatched row would reject a real pharmacy's entire file and
report it as their data being wrong. It is not their data; it is our coverage.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from pharmaos_api.medication_names import medication_name_key
from pharmaos_api.timeutil import pharmacy_today

CREATE = "create"
LINK = "link"
REJECT = "reject"

# A barcode that identifies nothing. 12345678 is the placeholder a real Egyptian
# export used on 92% of its rows; a single repeated digit is the same idea.
_REPEATED_DIGIT = re.compile(r"^(\d)\1+$")
# Known placeholders that are not repeated digits. 12345678 is what a real
# Egyptian export carried on 92% of its rows: sequential, not random, and
# perfectly plausible to a length check.
_KNOWN_PLACEHOLDERS = {"12345678", "1234567890", "123456789012", "1234567890123", "12345678901234"}
_USABLE_GTIN_LENGTHS = {8, 12, 13, 14}
# The app's own shelf code shape (one or two letters, then a number). Duplicated
# here deliberately rather than imported: the classifier must be able to say what
# it will drop without a database or a service import.
_SHELF_PATTERN = re.compile(r"^[A-Z]{1,2}[1-9][0-9]?$")


def is_placeholder_barcode(value: str | None) -> bool:
    """Does this barcode identify nothing?

    THE ONE DEFINITION, and every write path asks it. It used to be reachable only through
    `usable_barcode`, which the pilot importer calls - so the importer stored a placeholder as
    absence while `catalog_service.add_barcode` and the release path stored whatever they were
    handed. A placeholder that reaches the database is a scan that will silently match the wrong
    medicine one day, and the rule only works if it is applied where barcodes are written.
    """

    text = str(value or "").strip()
    if not text:
        return False
    return text in _KNOWN_PLACEHOLDERS or bool(_REPEATED_DIGIT.match(text))


def usable_barcode(value: str | None) -> str | None:
    """The barcode, or None when it identifies nothing.

    Stored as absent rather than as the placeholder: a placeholder that reaches
    the database is a scan that will silently match the wrong medicine one day.
    """

    text = str(value or "").strip()
    if not text:
        return None
    if is_placeholder_barcode(text):
        return None
    if text.isdigit() and len(text) in _USABLE_GTIN_LENGTHS:
        return text
    return None


def file_fingerprint(raw: bytes) -> str:
    """The identity of the file being applied, for the double-apply guard.

    A pharmacist imports their stock, the screen is slow, they press it again.
    Nothing in a one-transaction import prevents that: each run is internally
    consistent and the shelf ends up doubled. Recording the fingerprint with the
    import makes the second apply a decision instead of an accident.
    """

    return hashlib.sha256(raw).hexdigest()


class ImportRowError(Exception):
    """A failure that names the row in the file's own numbering.

    With the whole file in one transaction a failure at row 30,000 rolls back
    29,999 good rows, so the only useful thing the error can do is tell the
    person who owns the file where to look.
    """

    def __init__(self, row_number: int, reason: str, detail: str = "") -> None:
        self.row_number = row_number
        self.reason = reason
        self.detail = detail
        message = f"row {row_number}: {reason}"
        if detail:
            message = f"{message} ({detail})"
        super().__init__(message)


@dataclass(frozen=True)
class ColumnMapping:
    """One pharmacy system's column names, mapped once and reused.

    Keyed by source system so the second pharmacy costs a review, not a project.
    """

    source_system: str
    trade_name: str
    trade_name_alt: str | None = None
    barcode: str | None = None
    quantity: str | None = None
    purchase_price: str | None = None
    selling_price: str | None = None
    batch: str | None = None
    expiry: str | None = None
    shelf_location: str | None = None
    reorder_point: str | None = None
    internal_code: str | None = None
    branch: str | None = None

    def get(self, row: Mapping[str, object], column: str | None) -> object:
        return row.get(column) if column else None


# The workbook the user's own catalogue pass produced, used as the reference
# SHAPE only - not as a rehearsal of a real pharmacy's book.
#
# Two facts about it, from the audit of 2026-12-13, that must travel with any
# number taken from it:
#   * purchase_price EQUALS the retail price on every row by construction, so the
#     margin is zero everywhere and the "stock at cost" total cannot stand in for
#     a cost-based valuation even approximately;
#   * it has no supplier column at all, so supplier opening balances cannot be
#     rehearsed from this file - that half of the reconciliation has only the
#     fixture we write.
#
# Its 33,374 rows are evidence about THROUGHPUT and about the mess a real export
# contains (placeholder barcodes, an unstorable shelf code, a duplicate name),
# and nothing else. The pilot cutover needs the pharmacy's actual stock, lot and
# cost export plus its opening balances.
PHARMAOS_WORKBOOK_V1 = ColumnMapping(
    source_system="pharmaos_workbook_v1",
    trade_name="trade_name_en",
    trade_name_alt="trade_name_ar",
    barcode="gtin",
    quantity="quantity",
    purchase_price="purchase_price",
    selling_price="price_egp",
    batch="batch_number",
    expiry="expiry_date",
    shelf_location="shelf_location",
    reorder_point="reorder_point",
    internal_code="internal_code",
    branch="branch",
)

MAPPINGS: dict[str, ColumnMapping] = {PHARMAOS_WORKBOOK_V1.source_system: PHARMAOS_WORKBOOK_V1}


@dataclass
class RowOutcome:
    kind: str
    reason: str
    row_number: int
    name: str = ""
    medication_id: str | None = None
    barcode: str | None = None


@dataclass
class ImportTotals:
    """The numbers the reconciliation gate compares with the pharmacy's own."""

    rows: int = 0
    created: int = 0
    linked: int = 0
    rejected: int = 0
    without_barcode: int = 0
    stock_at_cost: Decimal = field(default_factory=lambda: Decimal("0"))
    # A real pharmacy's shelf carries expired stock - that is why the expiry
    # screen exists. Those rows are imported, not dropped: the operator sees the
    # count and the value at cost before the switch, because it is money they are
    # about to write off.
    # A real barcode that already belongs to another item: the row still
    # imports, but the barcode is not stolen from the item that owns it.
    barcode_conflicts: int = 0
    # A shelf code the app cannot store: the stock still lands, without the
    # shelf. Losing stock over a shelf label would be the wrong trade, but the
    # operator needs the count because it is their aisles going missing.
    shelf_dropped: int = 0
    expired_rows: int = 0
    expired_stock_at_cost: Decimal = field(default_factory=lambda: Decimal("0"))
    items: int = 0
    reject_reasons: dict[str, int] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, stored: Mapping[str, object] | None) -> ImportTotals:
        """Rebuild the totals a finished import stored, so the reconciliation
        screen compares against the numbers the run actually produced rather
        than recomputing them from a database that has moved on."""

        if not stored:
            return cls()
        return cls(
            rows=int(str(stored.get("rows") or 0)),
            created=int(str(stored.get("created") or 0)),
            linked=int(str(stored.get("linked") or 0)),
            rejected=int(str(stored.get("rejected") or 0)),
            without_barcode=int(str(stored.get("without_barcode") or 0)),
            stock_at_cost=_decimal(stored.get("stock_at_cost")) or Decimal("0"),
            barcode_conflicts=int(str(stored.get("barcode_conflicts") or 0)),
            shelf_dropped=int(str(stored.get("shelf_dropped") or 0)),
            expired_rows=int(str(stored.get("expired_rows") or 0)),
            expired_stock_at_cost=_decimal(stored.get("expired_stock_at_cost")) or Decimal("0"),
            items=int(str(stored.get("items") or 0)),
            reject_reasons=_reject_reasons(stored.get("reject_reasons")),
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "rows": self.rows,
            "created": self.created,
            "linked": self.linked,
            "rejected": self.rejected,
            "without_barcode": self.without_barcode,
            "stock_at_cost": str(self.stock_at_cost),
            "barcode_conflicts": self.barcode_conflicts,
            "shelf_dropped": self.shelf_dropped,
            "expired_rows": self.expired_rows,
            "expired_stock_at_cost": str(self.expired_stock_at_cost),
            "items": self.items,
            "reject_reasons": dict(sorted(self.reject_reasons.items())),
        }


def _reject_reasons(value: object) -> dict[str, int]:
    """Stored counts come back from JSON, so every key and value is text."""

    if not isinstance(value, Mapping):
        return {}
    return {str(k): int(str(v)) for k, v in value.items()}


def _decimal(value: object) -> Decimal | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        amount = Decimal(str(value).strip())
        return amount if amount.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def _expiry(value: object) -> dt.date | None:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y", "%m/%Y", "%Y-%m"):
        try:
            parsed = dt.datetime.strptime(text, fmt)
        except ValueError:
            continue
        return parsed.date()
    return None


def classify_rows(
    rows: Iterable[tuple[int, Mapping[str, object]]],
    mapping: ColumnMapping,
    *,
    by_barcode: Mapping[str, str] | None = None,
    by_name: Mapping[str, str] | None = None,
    today: dt.date | None = None,
) -> tuple[list[RowOutcome], ImportTotals]:
    """Classify every row and total what it would import. Writes nothing.

    ``today`` only splits already-expired rows out of the totals; it never
    rejects them. Stock that expired before the switch is real stock the
    pharmacy still holds, and dropping it would leave the reconciliation short by
    exactly the amount they need to write off.
    """

    by_barcode = by_barcode or {}
    by_name = by_name or {}
    outcomes: list[RowOutcome] = []
    totals = ImportTotals()
    seen_batches: set[tuple[str, str]] = set()
    item_names: set[str] = set()

    for row_number, row in rows:
        totals.rows += 1
        name_en = str(mapping.get(row, mapping.trade_name) or "").strip()
        name_alt = str(mapping.get(row, mapping.trade_name_alt) or "").strip()
        name = name_en or name_alt
        barcode = usable_barcode(mapping.get(row, mapping.barcode))  # type: ignore[arg-type]
        quantity = _decimal(mapping.get(row, mapping.quantity))
        cost = _decimal(mapping.get(row, mapping.purchase_price))
        expiry = _expiry(mapping.get(row, mapping.expiry))
        batch = str(mapping.get(row, mapping.batch) or "").strip()

        reason = ""
        if not name:
            reason = "no_name"
        elif quantity is not None and quantity < 0:
            reason = "negative_quantity"
        elif cost is not None and cost < 0:
            reason = "negative_cost"
        elif expiry is None and (quantity is None or quantity != 0):
            # A row with nothing on the shelf is the item list, not a lot: a
            # pharmacy's export carries every item it has ever stocked, and an
            # item with no stock has no expiry to read. Requiring one would drop
            # the item itself over a blank cell that describes nothing.
            reason = "expiry_unreadable"
        elif batch and (medication_name_key(name), batch) in seen_batches:
            reason = "duplicate_batch"
        if reason:
            totals.rejected += 1
            totals.reject_reasons[reason] = totals.reject_reasons.get(reason, 0) + 1
            outcomes.append(RowOutcome(REJECT, reason, row_number, name=name, barcode=barcode))
            continue

        if batch:
            seen_batches.add((medication_name_key(name), batch))
        if barcode is None:
            totals.without_barcode += 1
        # Reported by the dry run as well as acted on by the apply step: the
        # operator should see how many aisles will arrive unnamed.
        shelf = str(mapping.get(row, mapping.shelf_location) or "").strip()
        if shelf and not _SHELF_PATTERN.match(shelf.upper()):
            totals.shelf_dropped += 1

        medication_id = None
        link_reason = ""
        if barcode and barcode in by_barcode:
            medication_id = by_barcode[barcode]
            link_reason = "matched_barcode"
        elif medication_name_key(name) in by_name:
            medication_id = by_name[medication_name_key(name)]
            link_reason = "matched_name"

        if medication_id:
            totals.linked += 1
            outcomes.append(
                RowOutcome(
                    LINK,
                    link_reason,
                    row_number,
                    name=name,
                    medication_id=medication_id,
                    barcode=barcode,
                )
            )
        else:
            totals.created += 1
            outcomes.append(RowOutcome(CREATE, "new_item", row_number, name=name, barcode=barcode))

        if quantity is not None and cost is not None:
            totals.stock_at_cost += quantity * cost
            if today is not None and expiry is not None and expiry < today:
                totals.expired_rows += 1
                totals.expired_stock_at_cost += quantity * cost
        item_names.add(medication_name_key(name))

    totals.items = len(item_names)
    return outcomes, totals


def catalogue_indexes(
    catalogue: Sequence[Mapping[str, object]],
) -> tuple[dict[str, str], dict[str, str]]:
    """Barcode and normalised-name indexes over the shipped catalogue."""

    by_barcode: dict[str, str] = {}
    by_name: dict[str, str] = {}
    for entry in catalogue:
        medication_id = str(entry.get("medication_id") or "")
        if not medication_id:
            continue
        barcode = usable_barcode(entry.get("primary_barcode"))  # type: ignore[arg-type]
        if barcode:
            by_barcode.setdefault(barcode, medication_id)
        name = medication_name_key(str(entry.get("trade_name_en") or ""))  # type: ignore[arg-type]
        if name:
            by_name.setdefault(name, medication_id)
    return by_barcode, by_name


# Kept inside the existing job's import_totals JSON. Only the service that
# writes a pass may record its actuals; absent keys never mean zero.
OPENING_SNAPSHOT = "opening_snapshot"
REQUIRED_RECONCILIATION = frozenset({"stock_at_cost", "customer_debt"})
_MONEY = Decimal("0.01")


async def _lock_opening_pass(
    session: object, job_id: object, branch_id: object, pass_key: str
) -> dict[str, object]:
    from sqlalchemy import text

    from pharmaos_api.errors import ApiError, ErrorCode

    job = (
        await session.execute(  # type: ignore[attr-defined]
            text(
                "SELECT import_totals, signed_off_at FROM catalog_import_jobs"
                " WHERE id = :j AND NOT is_deleted FOR UPDATE"
            ).bindparams(j=job_id)
        )
    ).one_or_none()
    if job is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Opening import job not found.")
    totals = dict(job.import_totals or {})
    opening = dict(totals.get(OPENING_SNAPSHOT, {}))
    if job.signed_off_at is not None or pass_key in opening:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 409, message="Opening pass is already locked.")
    if opening.get("branch_id", str(branch_id)) != str(branch_id):
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 409, message="Opening passes must share a branch."
        )
    opening["branch_id"] = str(branch_id)
    totals[OPENING_SNAPSHOT] = opening
    return totals


async def _save_opening_pass(
    session: object,
    job_id: object,
    payload: dict[str, object],
    pass_key: str,
    amount: Decimal | None,
) -> None:
    from sqlalchemy import text

    opening = payload[OPENING_SNAPSHOT]
    if not isinstance(opening, dict):
        raise ValueError("opening pass was not locked")
    opening[pass_key] = None if amount is None else str(amount)
    await session.execute(  # type: ignore[attr-defined]
        text(
            "UPDATE catalog_import_jobs SET import_totals = CAST(:t AS JSONB) WHERE id = :j"
        ).bindparams(t=json.dumps(payload), j=job_id)
    )


async def apply_import(
    session: object,
    *,
    actor: object,
    branch_id: object,
    rows: Iterable[tuple[int, Mapping[str, object]]],
    mapping: ColumnMapping,
    import_job_id: object | None = None,
    by_barcode: Mapping[str, str] | None = None,
    by_name: Mapping[str, str] | None = None,
    today: dt.date | None = None,
) -> ImportTotals:
    """Write a classified import through the ordinary receiving primitive.

    One transaction: the caller commits, so a failure at any row leaves the
    shelf exactly as it was. Stock goes through inventory_service.receive_batch
    with reference_type="pilot_import", so an imported batch is auditable in
    stock_movements exactly like a received purchase order and nobody has to
    reason about two kinds of stock entry.

    Expired opening stock is allowed - a pharmacy switching over is holding it -
    and lands dated as it is, on the expiry screen where it can be acted on.
    Every real barcode the file carried is kept against the item it created or
    linked, because those barcodes are the seed of every future match.
    """

    from sqlalchemy import text

    from pharmaos_api.medication_names import medication_name_key
    from pharmaos_api.models import Medication, MedicationBarcode
    from pharmaos_api.services import inventory_service

    snapshot = (
        await _lock_opening_pass(session, import_job_id, branch_id, "stock_at_cost")
        if import_job_id is not None
        else None
    )
    applied_stock = Decimal("0")
    applied_expired_stock = Decimal("0")
    stock_rows = 0
    stock_unanswered = False
    prepared = list(rows)
    outcomes, totals = classify_rows(
        prepared,
        mapping,
        by_barcode=by_barcode,
        by_name=by_name,
        today=today,
    )
    by_row = dict(prepared)
    created: dict[str, object] = {}
    #: The spellings this run has already placed, by fold. Deliberately the run
    #: and nothing else: a row is only ever linked to a medicine that another row
    #: OF THIS FILE put there. The catalogue is not consulted, because a fold is
    #: not an identity - two different items can share one - and an importer that
    #: attaches a row to a medicine it did not create is the one failure nobody
    #: notices until the stock does not match the shelf.
    spelled: dict[str, object] = {}

    for outcome in outcomes:
        if outcome.kind == REJECT:
            # Rejects are reported, not fatal: the file's bad rows are the
            # operator's to fix, and the good ones still land in this run.
            continue
        row = by_row[outcome.row_number]
        name = outcome.name
        medication_id = outcome.medication_id
        if outcome.kind == CREATE:
            key = medication_name_key(name)
            medication = created.get(key)
            if medication is None:
                # The item may already exist from an earlier file, an earlier
                # import of the same file, or a row of this one that spelled the
                # name differently. Linking to it is right, and it is now the same
                # decision the database makes: name_key comes from the one rule in
                # medication_names, which this import also keys its own cache
                # with, so the cache and uq_medications_name_key agree by
                # construction rather than by two implementations happening to
                # match. A row that joins an existing medicine keeps its own
                # spelling as an alias - not because two keys disagree, but
                # because a pharmacist should see the name the supplier printed.
                spelling = await _spelling_key(mapping.get(row, mapping.trade_name_alt), name)
                run_key = spelling[1] if spelling else None
                medication = spelled.get(run_key) if run_key else None
                if medication is not None:
                    totals.created -= 1
                    totals.linked += 1
                    alias = str(mapping.get(row, mapping.trade_name_alt) or "").strip() or None
                    stored_name = str(getattr(medication, "trade_name_ar", None) or "").strip()
                    if alias and alias != stored_name:
                        await _record_alias(
                            session,
                            medication_id=medication.id,  # type: ignore[attr-defined]
                            alias=alias,
                            source_row=outcome.row_number,
                            import_job_id=import_job_id,
                            actor_id=getattr(actor, "id", None),
                        )
                else:
                    # The item may already exist from an earlier file or an earlier import of the
                    # same file. Linking to it is right: creating a second row with the same
                    # name_key is impossible anyway (the database refuses it), and a crash at row
                    # 3,174 over a duplicate name is not something an operator can act on.
                    existing_id = (
                        await session.execute(  # type: ignore[attr-defined]
                            text(
                                "SELECT id FROM medications "
                                "WHERE name_key = :k AND NOT is_deleted LIMIT 1"
                            ).bindparams(k=medication_name_key(name))
                        )
                    ).scalar_one_or_none()
                    if existing_id is not None:
                        totals.created -= 1
                        totals.linked += 1
                        medication = await session.get(Medication, existing_id)  # type: ignore[attr-defined]
                        created[key] = medication
                    else:
                        _alt_name, _alt_basis = arabic_name(
                            name, mapping.get(row, mapping.trade_name_alt)
                        )
                        medication = Medication(
                            trade_name=name[:255],
                            name_key=medication_name_key(name),
                            trade_name_ar=_alt_name,
                            arabic_name_basis=_alt_basis,
                            scientific_name=(
                                str(mapping.get(row, "scientific_name") or "").strip()[:255] or None
                            ),
                            manufacturer=(
                                str(mapping.get(row, "manufacturer") or "").strip()[:255] or None
                            ),
                            import_job_id=import_job_id,
                            source_row=outcome.row_number,
                            is_active=True,
                        )
                        session.add(medication)  # type: ignore[attr-defined]
                        await session.flush()  # type: ignore[attr-defined]
                        created[key] = medication
                        if spelling:
                            await _queue_duplicate_candidate(
                                session,
                                fold=spelling[0],
                                key=spelling[1],
                                medication=medication,
                                source_row=outcome.row_number,
                                internal_code=mapping.get(row, mapping.internal_code),
                                import_job_id=import_job_id,
                                actor_id=getattr(actor, "id", None),
                            )
                if run_key:
                    spelled[run_key] = medication
            medication_id = str(medication.id)  # type: ignore[attr-defined]
            if outcome.barcode:
                taken = (
                    await session.execute(  # type: ignore[attr-defined]
                        text("SELECT 1 FROM medication_barcodes WHERE barcode = :b").bindparams(
                            b=outcome.barcode
                        )
                    )
                ).scalar_one_or_none()
                if taken is None:
                    session.add(  # type: ignore[attr-defined]
                        MedicationBarcode(
                            medication_id=medication.id,  # type: ignore[attr-defined]
                            barcode=outcome.barcode,
                            barcode_type="EAN13" if len(outcome.barcode) == 13 else "GTIN",
                            is_primary=True,
                        )
                    )
                else:
                    # Never take a barcode away from the item that owns it, and
                    # never fail the row for it: the item still imports, and the
                    # operator sees the conflict counted rather than as a crash.
                    totals.barcode_conflicts += 1

        quantity = _decimal(mapping.get(row, mapping.quantity))
        cost = _decimal(mapping.get(row, mapping.purchase_price))
        expiry = _expiry(mapping.get(row, mapping.expiry))
        batch_number = str(mapping.get(row, mapping.batch) or "").strip()
        if (
            quantity is None
            or quantity < 0
            or (quantity > 0 and (cost is None or not batch_number))
        ):
            stock_unanswered = True
        if quantity is None or quantity <= 0 or cost is None or expiry is None or not batch_number:
            continue
        # A shelf the app cannot store must not cost the pharmacy its stock. The
        # stock lands without it and the drop is counted, because a migration
        # that fails on row 2108 over a label is a migration nobody can run.
        shelf = str(mapping.get(row, mapping.shelf_location) or "").strip() or None
        if shelf is not None and not _SHELF_PATTERN.match(shelf.upper()):
            shelf = None
            totals.shelf_dropped += 1
        try:
            await inventory_service.receive_batch(
                session,  # type: ignore[arg-type]
                actor=actor,  # type: ignore[arg-type]
                branch_id=branch_id,  # type: ignore[arg-type]
                medication_id=uuid.UUID(str(medication_id)),
                batch_number=batch_number,
                expiry_date=expiry,
                quantity=quantity,
                purchase_price=cost,
                # Same rule as the catalogue import: the file is a person's figure.
                cost_source="manual",
                reference_type="pilot_import",
                reference_id=import_job_id,  # type: ignore[arg-type]
                shelf_location=shelf,
                allow_expired=True,
                # THE SAME RULE AS THE CATALOGUE IMPORT, AND IT MATTERS MORE HERE. A pharmacy's
                # switch week is when its whole stock arrives at once; booked as `purchase_in`, that
                # week is indistinguishable from a buying spree in the purchases report.
                movement_type="opening_in",
            )
        except Exception as exc:
            raise ImportRowError(outcome.row_number, "receive_failed", str(exc)) from exc
        stock_rows += 1
        applied_stock += quantity * cost
        if today is not None and expiry < today:
            applied_expired_stock += quantity * cost

    if import_job_id is not None and snapshot is not None:
        # Aggregate the actual received lines, then round once to the EGP scale.
        # A catalogue-only pass or rejected stock is not a verified zero.
        totals.stock_at_cost = applied_stock.quantize(_MONEY, rounding=ROUND_HALF_UP)
        totals.expired_stock_at_cost = applied_expired_stock.quantize(
            _MONEY, rounding=ROUND_HALF_UP
        )
        snapshot.update(totals.as_dict())
        await _save_opening_pass(
            session,
            import_job_id,
            snapshot,
            "stock_at_cost",
            (
                totals.stock_at_cost
                if stock_rows and not (totals.rejected or stock_unanswered)
                else None
            ),
        )

    return totals


async def _spelling_key(arabic_name: object, trade_name: object) -> tuple[str, str] | None:
    """The key a row is grouped by, or None when it must not be grouped at all.

    Three guards, and every one of them has to hold before two rows are called
    one medicine:

    * a row with no Arabic name has no key. An empty string is not a fold that
      matches every other product with no Arabic name - it is the absence of a
      key, and the importer must never group on absence. The Latin name is not a
      fallback either: name_key already covers it, and a fold is worth trusting
      only where the spelling is the thing that varies;
    * a key shorter than four characters is not a key. A short name folds onto
      unrelated short names, and one medicine with two names is not worth a
      single wrongly merged pair;
    * the digits must agree. The Arabic name often carries no strength and no
      pack ("فنتولين بخاخ" is every Ventolin), so the fold alone would merge a
      100mcg box with a 200 dose inhaler. The digit runs of the trade name are
      part of the key, which is the same rule the search screen uses so that 500
      never matches 1500.

    The fold is ``arabic_search_squash``'s Python twin (fold, then drop the
    spaces), so the file's two spellings of one medicine land on one key.
    """
    from pharmaos_api.services.arabic_search import fold

    text_value = str(arabic_name or "").strip()
    if not text_value:
        return None
    key = fold(text_value).replace(" ", "")
    if len(key) < 4:
        return None
    digits = sorted(set(re.findall(r"\d+", fold(text_value) + " " + fold(str(trade_name or "")))))
    return key, f"{key}#{'|'.join(digits)}"


async def _queue_duplicate_candidate(
    session: object,
    *,
    fold: str,
    key: str,
    medication: object,
    source_row: int,
    internal_code: str | None,
    import_job_id: object | None,
    actor_id: object | None,
) -> None:
    """A row whose KEY matched a medicine already in the catalogue, but which this
    import did NOT attach: queue the pair for a person.

    The importer's rule is that a fold is not an identity, so a row is only ever
    merged with a medicine another row of the same file placed. The price of that
    rule is silence, and a duplicate a pharmacist cannot see is the thing this
    product exists to prevent. So the pair goes into the review queue the trust
    screen already reads; nothing is attached, merged or blocked, and the import
    carries on.

    The condition is the SAME KEY the merge uses - the fold plus the digit runs -
    not the fold alone. Two rows with one key and no merge are a spelling
    duplicate, and a person can plausibly answer yes. Two rows whose digits
    differ are a 100mcg box and a 200-dose inhaler, and no pharmacist will ever
    merge them: queueing that is not a question, it is noise, and noise is what
    makes a person stop opening the queue at all. One rule, used twice.

    One row per pair: the pair is the identity of the candidate, not the run, so
    importing the same file twice does not queue the same question twice.
    """
    from sqlalchemy import text as _sql_text

    # The medicines sharing this fold: a tiny set, because the fold is indexed
    # and narrow. Their digits are computed here rather than in SQL so the
    # comparison uses exactly the function the merge uses.
    sharing = (
        await session.execute(  # type: ignore[attr-defined]
            _sql_text(
                "SELECT m.id, m.trade_name, m.trade_name_ar "
                "  FROM medications m "
                " WHERE m.name_ar_squash = :f "
                "   AND m.name_ar_squash <> '' "
                "   AND m.id <> :new "
                "   AND NOT m.is_deleted "
                " ORDER BY m.created_at, m.id"
            ).bindparams(
                f=fold,
                new=medication.id,  # type: ignore[attr-defined]
            )
        )
    ).all()

    existing_id = None
    for row_id, stored_en, stored_ar in sharing:
        stored = await _spelling_key(stored_ar, stored_en)
        if stored is not None and stored[1] == key:
            existing_id = (row_id, str(stored_ar or stored_en or ""))
            break
    if existing_id is None:
        return

    await session.execute(  # type: ignore[attr-defined]
        _sql_text(
            "INSERT INTO catalog_quarantine "
            "  (batch_id, source_row, internal_code, trade_name_en, trade_name_ar, "
            "   manufacturer, reason_code, reason_detail, payload, status, created_by) "
            "VALUES (NULL, :row, :code, :en, :ar, :man, 'possible_duplicate_spelling', "
            "        :detail, cast(:payload AS jsonb), 'quarantined', :by) "
            "ON CONFLICT DO NOTHING"
        ).bindparams(
            row=source_row,
            code=(internal_code or None),
            en=getattr(medication, "trade_name", None),  # type: ignore[attr-defined]
            ar=getattr(medication, "trade_name_ar", None),  # type: ignore[attr-defined]
            man=getattr(medication, "manufacturer", None),  # type: ignore[attr-defined]
            detail=(
                "This row was imported as its own product, and its name and pack are "
                f"{existing_id[1]!r} which is already in the catalogue. Nothing was merged: "
                "a reviewer decides whether the two are one medicine."
            ),
            payload=json.dumps(
                {
                    "fold": fold,
                    "medication_id": str(medication.id),  # type: ignore[attr-defined]
                    "existing_medication_id": str(existing_id[0]),
                    "import_job_id": str(import_job_id) if import_job_id is not None else None,
                },
                ensure_ascii=False,
            ),
            by=actor_id,
        )
    )


async def _record_alias(
    session: object,
    *,
    medication_id: object,
    alias: str,
    source_row: int,
    import_job_id: object | None,
    actor_id: object | None,
) -> None:
    """Keep the spelling the file used, so the next import recognises it.

    Insert-or-ignore on (medication_id, alias_squash): importing the same file
    twice must not accumulate the same alias twice, and the fold is what decides
    "the same alias".
    """
    from sqlalchemy import text as _sql_text

    await session.execute(  # type: ignore[attr-defined]
        _sql_text(
            "INSERT INTO medication_name_aliases "
            "  (medication_id, alias, alias_squash, source_kind, source_ref,"
            "   source_row, created_by) "
            "VALUES (:m, :a, arabic_search_squash(:a), 'import', :ref, :row, :by) "
            "ON CONFLICT (medication_id, alias_squash) WHERE NOT is_deleted DO NOTHING"
        ).bindparams(
            m=medication_id,
            a=alias[:255],
            ref=str(import_job_id) if import_job_id is not None else None,
            row=source_row,
            by=actor_id,
        )
    )


ARABIC_RANGES = ((0x0600, 0x06FF), (0x0750, 0x077F), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF))


def count_arabic(text: str) -> int:
    return sum(1 for ch in text if any(lo <= ord(ch) <= hi for lo, hi in ARABIC_RANGES))


def arabic_name(latin: str, alt: object) -> tuple[str | None, str]:
    """The Arabic name to store, and where it came from.

    Three states, and the middle one is the one that matters: a file whose
    Arabic column merely repeats the Latin name has NOT supplied an Arabic name,
    and storing it would put Latin text under an Arabic heading - a claim the
    file never made. Four Arabic characters is the floor, because one or two is
    a test row ("سسس") or a stray mark, not a name.

    Nothing is transliterated or inferred from another column: an item the file
    does not name in Arabic gets no Arabic name from this path.
    """

    raw = str(alt or "").strip()
    if not raw:
        return None, "absent"
    if count_arabic(raw) >= 4:
        return raw[:255], "pharmacy_file"
    # Latin repeated, or too little Arabic to be a name.
    return None, "absent"


RECONCILED_LINES: tuple[tuple[str, str], ...] = (
    ("stock_at_cost", "stock at cost"),
    ("customer_debt", "customer debt"),
    ("supplier_debt", "supplier debt"),
    ("item_count", "items"),
    ("expired_stock_at_cost", "expired stock at cost"),
)


@dataclass(frozen=True)
class ReconcileLine:
    """One line of the switch-day comparison: ours, theirs, and the difference.

    There is deliberately no pass/fail badge. The person signing needs to see
    whether a difference is rounding or a missing pallet, and a green tick over a
    four percent gap is worse than no screen at all.

    And ``theirs`` is None when the pharmacy has not supplied that figure - not
    zero. "They told us nothing" and "they told us nothing is owed" are different
    facts, and rendering them the same makes the difference column lie: our
    50,000 minus their absent 0 reads as a 50,000 gap when the truth is that
    nobody knows. A check that substitutes zero for the other side's answer is
    not a check.
    """

    key: str
    label: str
    ours: Decimal | None
    theirs: Decimal | None
    unreadable: bool = False

    @property
    def supplied(self) -> bool:
        """Both sides answered. A figure we cannot compute is as unanswered as one
        they did not give, and neither may render as zero."""

        return self.ours is not None and self.theirs is not None

    @property
    def declaration_status(self) -> str:
        if self.unreadable:
            return "unreadable"
        return "missing_from_export" if self.theirs is None else "provided"

    @property
    def difference(self) -> Decimal | None:
        if self.ours is None or self.theirs is None:
            return None
        return self.ours - self.theirs

    @property
    def balanced(self) -> bool | None:
        return None if self.difference is None else self.difference == 0

    def as_dict(self) -> dict[str, object]:
        return {
            "key": self.key,
            "label": self.label,
            "ours": None if self.ours is None else str(self.ours),
            "theirs": None if self.theirs is None else str(self.theirs),
            "difference": None if self.difference is None else str(self.difference),
            "supplied": self.supplied,
            "unreadable": self.unreadable,
            "balanced": self.balanced,
            "declaration_status": self.declaration_status,
            "required": self.key in REQUIRED_RECONCILIATION,
        }


def reconcile(
    ours: ImportTotals,
    theirs: Mapping[str, object],
    *,
    customer_debt: Decimal | None = None,
    supplier_debt: Decimal | None = None,
    stock_snapshot_only: bool = False,
    stock_at_cost: Decimal | None = None,
) -> list[ReconcileLine]:
    """Compare what the import produced with the pharmacy's own figures.

    Both sides are the numbers the same computation produced on the dry run, so a
    dry run that reconciles and a live import that reconciles mean the same
    thing.

    A figure either side did not supply stays None - it is not zero and not
    skipped. Zero on their side would read as "they told us nothing is owed"
    when the truth is that nobody asked them yet, and the difference column
    would then show our whole balance as a gap.
    """

    # Unknown opening balances stay unknown; the job never reads live ledgers.
    source: dict[str, Decimal | None] = {
        "stock_at_cost": stock_at_cost if stock_snapshot_only else ours.stock_at_cost,
        "customer_debt": customer_debt,
        "supplier_debt": supplier_debt,
        "item_count": Decimal(ours.items),
        "expired_stock_at_cost": ours.expired_stock_at_cost,
    }
    lines: list[ReconcileLine] = []
    for key, label in RECONCILED_LINES:
        their_raw = theirs.get(key)
        our_value = source[key]
        if their_raw is None or str(their_raw).strip() == "":
            lines.append(ReconcileLine(key=key, label=label, ours=our_value, theirs=None))
            continue
        raw = str(their_raw).strip().replace("\u066b", ".")
        their_value = _decimal(raw) if re.fullmatch(r"[+-]?\d{1,18}(?:\.\d{1,9})?", raw) else None
        scale = Decimal("1") if key == "item_count" else _MONEY
        if their_value is None or their_value != their_value.quantize(
            scale, rounding=ROUND_HALF_UP
        ):
            lines.append(
                ReconcileLine(key=key, label=label, ours=our_value, theirs=None, unreadable=True)
            )
            continue
        lines.append(
            ReconcileLine(
                key=key,
                label=label,
                ours=our_value,
                theirs=their_value.quantize(scale, rounding=ROUND_HALF_UP),
            )
        )
    return lines


def reconciliation_snapshot(job: object) -> tuple[str | None, list[str], Mapping[str, object]]:
    payload = getattr(job, "import_totals", None) or {}
    opening = payload.get(OPENING_SNAPSHOT)
    if not isinstance(opening, dict) or not opening.get("branch_id"):
        return None, sorted(REQUIRED_RECONCILIATION), {}
    missing = sorted(key for key in REQUIRED_RECONCILIATION if _decimal(opening.get(key)) is None)
    # Hash the entire figure snapshot, not just the job id or sign-off amounts.
    # A preview can never approve a changed scope or changed opening inputs.
    envelope = {"job_id": str(getattr(job, "id", "")), "totals": payload}
    revision = hashlib.sha256(json.dumps(envelope, sort_keys=True).encode()).hexdigest()
    return revision, missing, opening


def reconciliation_view(
    job: object, *, figures: Mapping[str, object] | None = None
) -> dict[str, object]:
    """The switch-day comparison for one import, as data.

    THIS MOVED OUT OF AN HTTP ROUTER AND IT IS NOT A DEMOTION. It lived in
    ``routers/catalog_import.py`` as ``_reconciliation_payload``, and when that router was retired
    (the pharmacy imports through ``POST /catalog/import`` now) the capability would have gone with
    the file that happened to host it. The logic was always here - ``reconciliation_snapshot``,
    ``reconcile_job`` and ``record_sign_off`` - so the shell moves too: the CLI command
    ``import-reconcile`` renders exactly this dict, and a support engineer reconciles an import the
    same way the screen used to.

    ``figures`` is what the pharmacy wrote down; omitting it reads what the job already recorded.
    """
    revision, missing, _ = reconciliation_snapshot(job)
    recorded = getattr(job, "their_figures", None) or {}
    valid_signature = bool(
        revision and not missing and recorded.get("_signed_snapshot_revision") == revision
    )
    lines = reconcile_job(job, recorded if figures is None else figures)
    signed_off_at = getattr(job, "signed_off_at", None)
    signed_off_by = getattr(job, "signed_off_by", None)
    return {
        "job_id": str(getattr(job, "id", "")),
        "lines": [line.as_dict() for line in lines],
        "unanswered": [line.key for line in lines if not line.supplied],
        "acknowledged_unanswered": (
            recorded.get("_acknowledged_unanswered", []) if valid_signature else []
        ),
        "snapshot_revision": revision,
        "opening_figures_missing": missing,
        "signed_off_at": (signed_off_at.isoformat() if valid_signature and signed_off_at else None),
        "signed_off_by": str(signed_off_by) if valid_signature and signed_off_by else None,
        "totals": ImportTotals.from_dict(getattr(job, "import_totals", None)).as_dict(),
    }


def reconcile_job(job: object, figures: Mapping[str, object]) -> list[ReconcileLine]:
    _, _, opening = reconciliation_snapshot(job)
    return reconcile(
        ImportTotals.from_dict(getattr(job, "import_totals", None)),
        figures,
        stock_snapshot_only=True,
        stock_at_cost=_decimal(opening.get("stock_at_cost")),
        customer_debt=_decimal(opening.get("customer_debt")),
        supplier_debt=_decimal(opening.get("supplier_debt")),
    )


class ReconciliationIncompleteError(Exception):
    """The reason and category keys needed by the sign-off screen."""

    def __init__(
        self, reason: str, keys: Sequence[str] = (), lines: Sequence[ReconcileLine] = ()
    ) -> None:
        self.reason = reason
        self.keys = list(keys)
        self.lines = [line.as_dict() for line in lines if line.key in self.keys]
        super().__init__(f"{reason}: {', '.join(keys)}")


async def record_sign_off(
    session: object,
    *,
    job: object,
    actor: object,
    their_figures: Mapping[str, object],
    snapshot_revision: str | None,
    acknowledged_unanswered: Sequence[str] = (),
) -> list[ReconcileLine]:
    """Close against exactly the job-bound opening snapshot the client previewed.

    The caller must hold the same job row lock the opening passes acquire so a
    write cannot slip between the revision check, comparison and commit.
    """
    revision, missing, _ = reconciliation_snapshot(job)
    if revision is None or missing:
        raise ReconciliationIncompleteError("opening_snapshot_missing", missing)
    if getattr(job, "signed_off_at", None) is not None:
        raise ReconciliationIncompleteError("already_signed")
    if snapshot_revision != revision:
        raise ReconciliationIncompleteError("opening_snapshot_changed")

    lines = reconcile_job(job, their_figures)
    unanswered = [line.key for line in lines if not line.supplied]
    requested_waivers = set(acknowledged_unanswered) - REQUIRED_RECONCILIATION
    waived = sorted(set(unanswered) & requested_waivers)
    blocking = [key for key in unanswered if key not in waived]
    if blocking:
        raise ReconciliationIncompleteError("figures_unanswered", blocking, lines)
    mismatches = [
        line.key
        for line in lines
        if line.key in REQUIRED_RECONCILIATION and line.balanced is not True
    ]
    if mismatches:
        raise ReconciliationIncompleteError("required_figures_mismatch", mismatches, lines)

    recorded = {line.key: their_figures[line.key] for line in lines if line.key in their_figures}
    if waived:
        recorded["_acknowledged_unanswered"] = waived
    recorded["_signed_snapshot_revision"] = revision
    job.their_figures = recorded  # type: ignore[attr-defined]
    job.signed_off_by = getattr(actor, "id", None)  # type: ignore[attr-defined]
    job.signed_off_at = dt.datetime.now(dt.UTC)  # type: ignore[attr-defined]
    await session.flush()  # type: ignore[attr-defined]
    return lines


@dataclass(frozen=True)
class OpeningBalanceMapping:
    """Where a pharmacy's customer sheet keeps its names, phones and balances."""

    source_system: str
    name: str
    balance: str
    phone: str | None = None
    notes: str | None = None


@dataclass(frozen=True)
class SupplierInvoiceLine:
    """One invoice the pharmacy still owes on the day it switches.

    A distributor's debt arrives itemised, because that is how it will be paid
    and disputed: one invoice at a time. The amount is what is still outstanding
    on it, positive meaning we owe.
    """

    supplier: str
    invoice_no: str
    amount: Decimal
    invoice_date: dt.date | None = None
    due_date: dt.date | None = None
    #: The row this came from in the pharmacy's file, for the report.
    row: int = 0


@dataclass
class BalanceTotals:
    rows: int = 0
    created: int = 0
    linked: int = 0
    rejected: int = 0
    unanswered: int = 0
    balance_total: Decimal = field(default_factory=lambda: Decimal("0"))
    reject_reasons: dict[str, int] = field(default_factory=dict)
    #: Supplier side only: how many invoices were posted, what they add up to,
    #: and the suppliers whose own declared balance disagreed with them.
    invoices: int = 0
    invoice_total: Decimal = field(default_factory=lambda: Decimal("0"))
    declared_mismatches: list[dict[str, object]] = field(default_factory=list)

    def as_dict(self) -> dict[str, object]:
        return {
            "rows": self.rows,
            "created": self.created,
            "linked": self.linked,
            "rejected": self.rejected,
            "unanswered": self.unanswered,
            "balance_total": str(self.balance_total),
            "reject_reasons": dict(sorted(self.reject_reasons.items())),
            "invoices": self.invoices,
            "invoice_total": str(self.invoice_total),
            "declared_mismatches": self.declared_mismatches,
        }


async def _stage_opening_draft(
    session: object,
    *,
    actor: object,
    branch_id: object,
    side: str,
    lines: list[dict[str, object]],
    switch_date: dt.date,
    note: str,
) -> None:
    """Stage what the file says as an opening-balance DRAFT. Posts nothing.

    The owner's rule (accepted 2026-12-14 23:50): an opening balance is a draft
    until somebody approves it. The cutover is exactly where that has to hold, so
    the import writes a claim and the ledger stays empty until an approver signs.
    Nothing blocks trading: a sale does not read the opening balance, so the
    pharmacy can open its doors while the figures wait for a signature.
    """
    from sqlalchemy import text

    from pharmaos_api.services import opening_balance_service

    currency = (
        await session.execute(  # type: ignore[attr-defined]
            text("SELECT currency_code FROM branches WHERE id = :b").bindparams(b=branch_id)
        )
    ).scalar_one()
    await opening_balance_service.save_draft(
        session,  # type: ignore[arg-type]
        actor=actor,  # type: ignore[arg-type]
        branch_id=branch_id,  # type: ignore[arg-type]
        side=side,
        lines=[
            opening_balance_service.OpeningLine(
                party_id=line["party_id"],  # type: ignore[arg-type]
                amount=Decimal(str(line["amount"])),
                reference=line.get("reference"),  # type: ignore[arg-type]
                note=line.get("note"),  # type: ignore[arg-type]
            )
            for line in lines
        ],
        switch_date=switch_date,
        currency_code=currency,
        note=note,
        commit=False,
    )


async def apply_customer_opening_balances(
    session: object,
    *,
    actor: object,
    branch_id: object,
    rows: Iterable[tuple[int, Mapping[str, object]]],
    mapping: OpeningBalanceMapping,
    switch_date: dt.date,
    import_job_id: object | None = None,
) -> BalanceTotals:
    """Import what each customer owed on the day the pharmacy switched.

    Each balance becomes ONE signed customer_ledger_entries row dated the switch
    day, so the running balance stays SUM(amount) for ever and the first
    collection nets against it like any other. A customer is matched by phone,
    then by exact name, and created if neither finds them - a pharmacy's debtor
    list contains people who are not in any other system.

    A row with no balance is counted as unanswered, never as zero: "owes
    nothing" and "the sheet had no figure" are different facts, and this is the
    number the reconciliation signs off against.
    """

    from sqlalchemy import text

    from pharmaos_api.models import Customer
    from pharmaos_api.models.privacy import DataSubject

    snapshot = (
        await _lock_opening_pass(session, import_job_id, branch_id, "customer_debt")
        if import_job_id is not None
        else None
    )
    totals = BalanceTotals()
    draft_lines: list[dict[str, object]] = []
    for _row_number, row in rows:
        totals.rows += 1
        name = str(row.get(mapping.name) or "").strip()
        phone = str(row.get(mapping.phone) or "").strip() if mapping.phone else ""
        raw_balance = row.get(mapping.balance)

        if not name:
            totals.rejected += 1
            totals.reject_reasons["no_name"] = totals.reject_reasons.get("no_name", 0) + 1
            continue
        if raw_balance is None or str(raw_balance).strip() == "":
            totals.unanswered += 1
            continue
        balance = _decimal(raw_balance)
        if balance is None:
            totals.rejected += 1
            totals.reject_reasons["balance_unreadable"] = (
                totals.reject_reasons.get("balance_unreadable", 0) + 1
            )
            continue

        customer = None
        if phone:
            customer = (
                await session.execute(  # type: ignore[attr-defined]
                    text(
                        "SELECT c.id FROM customers c "
                        "JOIN data_subjects s ON s.id = c.subject_id "
                        "WHERE s.phone = :p AND NOT c.is_deleted LIMIT 1"
                    ).bindparams(p=phone)
                )
            ).scalar_one_or_none()
        if customer is None:
            customer = (
                await session.execute(  # type: ignore[attr-defined]
                    text(
                        "SELECT c.id FROM customers c "
                        "JOIN data_subjects s ON s.id = c.subject_id "
                        "WHERE s.full_name = :n AND NOT c.is_deleted LIMIT 1"
                    ).bindparams(n=name)
                )
            ).scalar_one_or_none()
        if customer is None:
            # A customer is an account on a person (PDPL, 20261220000400): the name and
            # phone go on the subject, the account row only points at it.
            subject = DataSubject(full_name=name[:160], phone=phone[:32] or None)
            session.add(subject)  # type: ignore[attr-defined]
            await session.flush()  # type: ignore[attr-defined]
            created = Customer(subject_id=subject.id, is_active=True)
            session.add(created)  # type: ignore[attr-defined]
            await session.flush()  # type: ignore[attr-defined]
            customer = created.id
            totals.created += 1
        else:
            totals.linked += 1

        balance = balance.quantize(_MONEY, rounding=ROUND_HALF_UP)
        if balance != 0:
            draft_lines.append(
                {
                    "party_id": customer,
                    "amount": str(balance),
                    "reference": None,
                    "note": f"opening balance {switch_date.isoformat()}",
                }
            )
            totals.balance_total += balance

    if draft_lines:
        await _stage_opening_draft(
            session,
            actor=actor,
            branch_id=branch_id,
            side="customer",
            lines=draft_lines,
            switch_date=switch_date,
            note=f"cutover import {switch_date.isoformat()}",
        )
    if import_job_id is not None and snapshot is not None:
        await _save_opening_pass(
            session,
            import_job_id,
            snapshot,
            "customer_debt",
            (
                totals.balance_total
                if totals.rows and not (totals.rejected or totals.unanswered)
                else None
            ),
        )
    return totals


async def apply_supplier_opening_balances(
    session: object,
    *,
    actor: object,
    branch_id: object,
    rows: Iterable[tuple[int, Mapping[str, object]]],
    mapping: OpeningBalanceMapping,
    switch_date: dt.date,
    import_job_id: object | None = None,
    invoices: Sequence[SupplierInvoiceLine] = (),
) -> BalanceTotals:
    """What the pharmacy owed each distributor on the switch day.

    Two shapes, decided by what the pharmacy's file actually knows:

      * a supplier with rows in the invoice sheet is posted ONE ENTRY PER INVOICE,
        with the distributor's own invoice number in `reference`. That is the
        debt a pharmacy can pay and dispute line by line, and it is why the
        reference column exists;
      * a supplier with only a balance is posted as one opening_balance entry.

    Either way the supplier's balance stays SUM(amount) for ever and every later
    delivery or payment moves the same number. A supplier in credit is a negative
    opening balance, which is real - it means we paid ahead.

    Where the file gives both, the invoices are what is posted and a disagreement
    with the declared balance is reported rather than averaged away: the two
    numbers came from the same system, so one of them is wrong and the operator
    can say which.
    """

    from sqlalchemy import text

    from pharmaos_api.models import Supplier

    snapshot = (
        await _lock_opening_pass(session, import_job_id, branch_id, "supplier_debt")
        if import_job_id is not None
        else None
    )
    totals = BalanceTotals()
    by_supplier: dict[str, list[SupplierInvoiceLine]] = {}
    for line in invoices:
        by_supplier.setdefault(medication_name_key(line.supplier), []).append(line)
    invoiced_suppliers: set[str] = set()

    async def _supplier_id(name: str) -> object:
        supplier_id = (
            await session.execute(  # type: ignore[attr-defined]
                text(
                    "SELECT id FROM suppliers WHERE name = :n AND NOT is_deleted LIMIT 1"
                ).bindparams(n=name)
            )
        ).scalar_one_or_none()
        if supplier_id is None:
            supplier = Supplier(name=name[:200], is_active=True)
            session.add(supplier)  # type: ignore[attr-defined]
            await session.flush()  # type: ignore[attr-defined]
            supplier_id = supplier.id
            totals.created += 1
        else:
            totals.linked += 1
        return supplier_id

    draft_lines: list[dict[str, object]] = []

    async def _post_invoices(supplier_id: object, lines: Sequence[SupplierInvoiceLine]) -> Decimal:
        posted = Decimal("0")
        for line in lines:
            stored = line.amount.quantize(_MONEY, rounding=ROUND_HALF_UP)
            if stored == 0:
                raise ValueError("an opening invoice needs an outstanding amount")
            number = line.invoice_no.strip()[:60]
            if not number:
                raise ValueError("an opening invoice needs the distributor's invoice number")
            parts: list[str] = []
            if line.invoice_date is not None:
                parts.append(f"dated {line.invoice_date.isoformat()}")
            if line.due_date is not None:
                parts.append(f"due {line.due_date.isoformat()}")
            draft_lines.append(
                {
                    "party_id": supplier_id,
                    "amount": str(stored),
                    "reference": number,
                    "note": ("carried over" + (": " + ", ".join(parts) if parts else ""))[:200],
                }
            )
            posted += stored
            totals.invoices += 1
            totals.invoice_total += stored
        return posted

    for _row_number, row in rows:
        totals.rows += 1
        name = str(row.get(mapping.name) or "").strip()
        raw_balance = row.get(mapping.balance)
        if not name:
            totals.rejected += 1
            totals.reject_reasons["no_name"] = totals.reject_reasons.get("no_name", 0) + 1
            continue
        lines = by_supplier.get(medication_name_key(name), [])
        declared: Decimal | None = None
        if raw_balance is not None and str(raw_balance).strip() != "":
            declared = _decimal(raw_balance)
            if declared is None:
                totals.rejected += 1
                totals.reject_reasons["balance_unreadable"] = (
                    totals.reject_reasons.get("balance_unreadable", 0) + 1
                )
                continue
        if not lines and declared is None:
            # Neither a balance nor an invoice: nothing to post, and not a zero.
            totals.unanswered += 1
            continue

        supplier_id = await _supplier_id(name)
        invoiced_suppliers.add(medication_name_key(name))
        if lines:
            posted = await _post_invoices(supplier_id, lines)
            if declared is not None:
                difference = declared.quantize(_MONEY, rounding=ROUND_HALF_UP) - posted
                if difference != 0:
                    totals.declared_mismatches.append(
                        {
                            "supplier": name,
                            "declared": str(declared.quantize(_MONEY, rounding=ROUND_HALF_UP)),
                            "invoiced": str(posted),
                            "difference": str(difference),
                        }
                    )
            totals.balance_total += posted
            continue

        if declared is None:  # unreachable: no lines and no balance returned above
            continue
        balance = declared.quantize(_MONEY, rounding=ROUND_HALF_UP)
        if balance != 0:
            draft_lines.append(
                {
                    "party_id": supplier_id,
                    "amount": str(balance),
                    "reference": None,
                    "note": f"opening balance {switch_date.isoformat()}",
                }
            )
            totals.balance_total += balance

    # A distributor that appears only in the invoice sheet is still owed money,
    # so the supplier is created from the invoice rather than dropped.
    for key, lines in by_supplier.items():
        if key in invoiced_suppliers:
            continue
        name = lines[0].supplier.strip()
        if not name:
            continue
        totals.rows += 1
        supplier_id = await _supplier_id(name[:200])
        posted = await _post_invoices(supplier_id, lines)
        totals.balance_total += posted

    if draft_lines:
        await _stage_opening_draft(
            session,
            actor=actor,
            branch_id=branch_id,
            side="supplier",
            lines=draft_lines,
            switch_date=switch_date,
            note=f"cutover import {switch_date.isoformat()}",
        )

    if import_job_id is not None and snapshot is not None:
        await _save_opening_pass(
            session,
            import_job_id,
            snapshot,
            "supplier_debt",
            (
                totals.balance_total
                if totals.rows and not (totals.rejected or totals.unanswered)
                else None
            ),
        )
    return totals


async def post_supplier_payable(
    session: object,
    *,
    actor: object,
    branch_id: object,
    supplier_id: object,
    amount: Decimal,
    purchase_order_id: object,
    note: str = "",
    supplier_invoice_number: str | None = None,
    supplier_invoice_date: object | None = None,
) -> None:
    """A delivery arrived: the pharmacy now owes this much more.

    Called from receiving so a purchase creates a payable instead of stock that
    appears to have been free. Without it an opening balance goes stale on the
    second day - they receive a delivery, owe more, and the ledger still shows
    the switch-day number.
    """

    from sqlalchemy import text

    if amount <= 0:
        raise ValueError("a payable must be positive; payments are negative entries")
    # THE DISTRIBUTOR'S OWN PAPER (20261229001100). The ledger row carried the pharmacy's day and a
    # note reading "PO PO-...", so the statement the distributor sends - which quotes THEIR invoice
    # number and THEIR date - could not be matched to a row. Both are recorded here when the
    # delivery names them; NULL means the paper did not say, not that it had none.
    # THE DUE DATE, RECORDED ONCE (20261229001200). The terms are a NUMBER on the supplier
    # (payment_terms_days), not a parse of the free-text label, and the date is computed here from
    # the day the debt belongs to and stored - so changing a supplier's terms next month cannot
    # move an invoice that was already agreed for a date. No terms on file means no date: NULL is
    # "not recorded", never "due today".
    terms_days = (
        await session.execute(  # type: ignore[attr-defined]
            text("SELECT payment_terms_days FROM suppliers WHERE id = :s").bindparams(s=supplier_id)
        )
    ).scalar_one_or_none()
    # isinstance, not truthiness: the parameter is typed `object | None` because some callers hand
    # it a raw imported cell, and `object + timedelta` is the error mypy raised.
    base_day = (
        supplier_invoice_date if isinstance(supplier_invoice_date, dt.date) else pharmacy_today()
    )
    due_date = base_day + dt.timedelta(days=int(terms_days)) if terms_days is not None else None
    await session.execute(  # type: ignore[attr-defined]
        text(
            "INSERT INTO supplier_ledger_entries"
            " (branch_id, supplier_id, entry_type, amount, purchase_order_id, note,"
            "  business_day, created_by, supplier_invoice_number, supplier_invoice_date, due_date)"
            " VALUES (:b, :s, 'purchase_invoice', :a, :po, :note, :d, :u, :inv, :inv_date, :due)"
        ).bindparams(
            b=branch_id,
            s=supplier_id,
            a=amount,
            po=purchase_order_id,
            note=note[:200] or None,
            u=getattr(actor, "id", None),
            d=pharmacy_today(),
            inv=(supplier_invoice_number or None),
            inv_date=supplier_invoice_date,
            due=due_date,
        )
    )


async def post_supplier_payment(
    session: object,
    *,
    actor: object,
    branch_id: object,
    supplier_id: object,
    amount: Decimal,
    method: str,
    note: str = "",
    reference: str = "",
    idempotency_key: str | None = None,
    idempotency_fingerprint: str | None = None,
) -> uuid.UUID:
    """We paid a distributor: the debt goes down by an ordinary negative entry.

    Without this the supplier balance only ever grows, which makes the
    reconciliation line look answered while being a running total of everything
    ever bought - worse than an unanswered line, because nobody investigates a
    number that looks plausible.

    The method is required by the source constraint on purpose: money left the
    pharmacy one way or another, and "we paid" with no route is not a fact.

    RETURNS THE ROW'S ID, because this row is one half of a payment. A cash payment also takes
    the money out of a drawer (20261225000400), and the movement that records it names this row;
    supplier_service.pay_supplier is the only caller that needs the id, and it needs it to write
    both halves in one transaction. Nothing about the ledger row itself changed.
    """

    from sqlalchemy import text

    if amount <= 0:
        raise ValueError("a payment must be positive; it is stored as a negative entry")
    if method not in ("cash", "bank", "cheque"):
        raise ValueError("a supplier payment needs a method: cash, bank or cheque")
    # THE PAYMENT'S DOCUMENT NUMBER (20261229001000), allocated here because this row is written in
    # raw SQL and no ORM insert_numbered path can wrap it. Same rule, same counter: SP-YYYYMMDD-NNNN
    # per branch and per local day.
    from pharmaos_api.services import numbering

    entry_number = await numbering.next_number(
        session,  # type: ignore[arg-type]
        branch_id=branch_id,  # type: ignore[arg-type]
        doc_type=numbering.SUPPLIER_PAYMENT,
    )
    row = await session.execute(  # type: ignore[attr-defined]
        text(
            "INSERT INTO supplier_ledger_entries"
            " (branch_id, supplier_id, entry_type, amount, method, note, reference,"
            "  business_day, created_by, idempotency_key, idempotency_fingerprint, entry_number)"
            " VALUES (:b, :s, 'supplier_payment', :a, :m, :note, :ref, :d, :u, :k, :fp, :num)"
            " RETURNING id"
        ).bindparams(
            num=entry_number,
            b=branch_id,
            s=supplier_id,
            a=-abs(amount),
            m=method,
            note=note[:200] or None,
            ref=reference.strip()[:60] or None,
            u=getattr(actor, "id", None),
            d=pharmacy_today(),
            k=idempotency_key,
            fp=idempotency_fingerprint,
        )
    )
    # THE BOUNDARY, ANNOTATED ONCE. `row` is a Core result, so scalar_one() is Any and the
    # function's declared uuid.UUID was never checked against it. The insert returns the id
    # it wrote.
    new_id: uuid.UUID = row.scalar_one()
    return new_id
