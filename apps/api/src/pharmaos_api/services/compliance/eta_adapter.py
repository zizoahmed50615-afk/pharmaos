"""ETA e-receipt PORT/ADAPTER (P2-M10).

The compliance gate (Phase-2 plan): this module is the PORT - the document builder, the chain, the
error taxonomy and the adapter selection. The transport lives in eta_http_adapter.py.

  - get_adapter() selects the REAL adapter when an ETA client id is configured, the local simulator
    only when compliance_simulator_enabled is set (a development flag, off by default), and an
    adapter that refuses everything when neither applies. Absence of a credential never selects the
    simulator: the failure mode that looks fine is the one that matters.
  - The simulator "signs" with a deterministic stand-in seal (a base64 SHA-256 of the canonical
    payload, NOT a real X.509 signature) and "accepts" the submission, returning a synthetic UUID
    and QR. In production the fail-closed gate refuses it before a row is touched.
  - The real adapter sends the document and asks the authority for its verdict; it sends no
    signature, because ETA states signature validation is not deployed yet.

⚠️ No real ETA acceptance is ever claimed without real credentials. A row accepted by the simulator
is SIMULATOR-accepted; production readiness is "pending credentials" until a real submission comes
back validated.
"""

import base64
import datetime as dt
import hashlib
import json
import logging
import uuid
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from pharmaos_api.config import get_settings

UTC = dt.UTC

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class EtaReceiptVerdict:
    """What Get Receipt Details says about a submitted receipt.

    `status` is the authority's word: Valid, Invalid or Cancelled. `reasons` carries the
    per-field errors it returns for an Invalid receipt, because "invalid" alone tells a
    pharmacist nothing they can act on.
    """

    status: str
    reasons: tuple[str, ...] = ()
    simulated: bool = False


@dataclass(frozen=True)
class EtaSubmissionResult:
    eta_uuid: str
    qr_data: str
    accepted: bool


#: The only two coding schemes a receipt line may name. `INTERNAL` is not one of them: a line
#: carrying it cannot come back valid, so it is refused here rather than sent and invalidated.
#: ETA's itemType is the CODING SCHEMA, never the symbology the scanner read. The receipt schema
#: (documents/receipt-v1-2/) says itemType "must be GS1 or EGS for this version" and that itemCode
#: is mandatory: there is no third value, and the code cannot be left out.
ITEM_TYPES = ("GS1", "EGS")

#: Symbologies whose payload IS a GS1 identifier: an EAN-13 barcode encodes a GTIN-13, a UPC-A
#: encodes a GTIN-12, and a GS1 DataMatrix carries the GTIN inside an element string. The digits go
#: out unchanged; only the NAME of the coding schema changes. Sending the symbology's name
#: ("EAN13") was a value ETA never accepts, and because the builder refused it locally a scanned
#: sale could not be completed at all.
GS1_SYMBOLOGIES = frozenset(
    {
        "GS1",
        "GS1DATAMATRIX",
        "GS1DATABAR",
        "DATAMATRIX",
        "EAN",
        "EAN13",
        "EAN8",
        "UPC",
        "UPCA",
        "UPCE",
        "GTIN",
        "GTIN8",
        "GTIN12",
        "GTIN13",
        "GTIN14",
        "ITF",
        "ITF14",
    }
)


def eta_item_type(code_type: object, item_code: object) -> str:
    """ETA's itemType for a line: the coding schema, resolved from whatever the catalogue knows.

    Never raises and never returns anything outside ITEM_TYPES, because this is on the path a sale
    takes: a value the builder refuses locally is a sale that cannot be completed, which is worse
    than a document the authority rejects with a reason.

    A GS1 symbology (EAN-13, UPC-A, GS1 DataMatrix, ...) means the digits are a GTIN, so the line
    goes out as GS1. A bare 12, 13 or 14 digit code with no recorded symbology is a GTIN too. Any
    other code is the pharmacy's own reference: it is named EGS, which is ETA's own code system for
    goods with no GS1 code, and ETA's code validator answers whether that code is registered.
    Naming an internal reference GS1 would be a false statement in a tax document.
    """
    symbol = str(code_type or "").strip().upper().replace("-", "").replace("_", "").replace(" ", "")
    if symbol in GS1_SYMBOLOGIES:
        return "GS1"
    if symbol == "EGS":
        return "EGS"
    digits = str(item_code or "").strip()
    if digits.isdigit() and len(digits) in (12, 13, 14):
        return "GS1"
    return "EGS"


#: Mandatory parts of ETA's seller block. None of them can be invented, and all of them are the
#: pharmacy's own registration data, so a missing one is named rather than defaulted.
SELLER_REQUIRED = ("rin", "companyTradeName", "branchCode", "deviceSerialNumber", "activityCode")
BRANCH_ADDRESS_REQUIRED = ("country", "governate", "regionCity", "street", "buildingNumber")


def _money(value: object) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise EtaAdapterError(f"not a decimal amount: {value!r}") from exc


def _utc_stamp(value: object) -> str:
    """ETA's `yyyy-mm-ddThh:mm:ssZ`.

    An aware instant is converted. A naive one is read in the device's own zone
    (`Settings.device_timezone`, Africa/Cairo with DST) and never assumed to be UTC: a
    two-hour shift makes ETA reject the issuance date as being in the future, and the receipt
    would be printed before anyone noticed.
    """
    if isinstance(value, dt.datetime):
        moment = value
    elif value:
        try:
            moment = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError as exc:
            raise EtaAdapterError(f"issued_at is not a timestamp: {value!r}") from exc
    else:
        raise EtaAdapterError("the payload has no issued_at; a receipt cannot be dated by default")
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=ZoneInfo(get_settings().device_timezone))
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _document_kind(payload: dict) -> str:
    """Which of ETA's three eReceipt document types this payload is."""
    document_type = str(payload.get("document_type") or "").lower()
    original = payload.get("original")
    original = original if isinstance(original, dict) else {}
    if document_type == "return_without_reference" or original.get("not_in_system"):
        return "return_without_reference"
    if document_type in ("return_receipt", "credit_note"):
        return "return_receipt"
    return "receipt"


#: Which settings column feeds which ETA seller field, in the order the document is built.
SELLER_SETTINGS_SOURCES = (
    ("tax_registration_no", "rin"),
    ("pharmacy_name", "companyTradeName"),
    ("eta_branch_code", "branchCode"),
    ("eta_activity_code", "activityCode"),
)

#: The split branch address. ETA requires these five separately; a single free-text address cannot
#: be split reliably, and a wrong split is a rejected document rather than a cosmetic problem.
ADDRESS_SETTINGS_SOURCES = (
    ("eta_address_country", "country"),
    ("eta_address_governate", "governate"),
    ("eta_address_region_city", "regionCity"),
    ("eta_address_street", "street"),
    ("eta_address_building_number", "buildingNumber"),
)


def _setting_text(settings: object, name: str) -> str | None:
    value = getattr(settings, name, None)
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def seller_from_settings(settings: object, *, device_serial: str | None) -> dict[str, object]:
    """The internal seller payload for one branch, from its settings row.

    The ETA fields are the ones `_seller_block` demands. `name` and `tax_registration_no` are kept
    beside them because the stored payload has always carried those two keys and screens read it.
    A missing value stays None and is named when a document is built, never defaulted here - with
    one exception, the country: `country_code` is this product's own configured country (EG by
    default) and ETA wants the same ISO code, so using it is the honest fallback, not a guess.
    """
    rin = _setting_text(settings, "tax_registration_no")
    name = _setting_text(settings, "pharmacy_name")
    country = _setting_text(settings, "eta_address_country") or _setting_text(
        settings, "country_code"
    )
    return {
        "name": name,
        "tax_registration_no": rin,
        "rin": rin,
        "companyTradeName": name,
        "branchCode": _setting_text(settings, "eta_branch_code"),
        "deviceSerialNumber": device_serial,
        "activityCode": _setting_text(settings, "eta_activity_code"),
        "branchAddress": {
            "country": country,
            "governate": _setting_text(settings, "eta_address_governate"),
            "regionCity": _setting_text(settings, "eta_address_region_city"),
            "street": _setting_text(settings, "eta_address_street"),
            "buildingNumber": _setting_text(settings, "eta_address_building_number"),
        },
    }


def seller_block_missing(settings: object, *, device_serial: str | None) -> list[str]:
    """What this branch still has to fill in before ETA will accept a receipt from it.

    Each entry names the settings column and the ETA field it feeds, so the answer says both what
    to fill in and where the authority expects it. An empty list means the block is complete. The
    device serial is checked too: it comes from the installation's licence rather than a settings
    form, so when it is absent the entry says that instead of naming a column nobody can edit.
    """
    seller = seller_from_settings(settings, device_serial=device_serial)
    address = seller["branchAddress"]
    if not isinstance(address, dict):
        raise TypeError("seller.branchAddress must be an object")
    missing = [
        f"{column} (seller.{field})"
        for column, field in SELLER_SETTINGS_SOURCES
        if not seller.get(field)
    ]
    missing += [
        f"{column} (seller.branchAddress.{field})"
        for column, field in ADDRESS_SETTINGS_SOURCES
        if not address.get(field)
    ]
    if not seller.get("deviceSerialNumber"):
        missing.append(
            "device serial (seller.deviceSerialNumber): read from the licence hardware id, so this "
            "one is a licence/activation problem, not a settings form"
        )
    return missing


def _seller_block(payload: dict) -> dict:
    seller = payload.get("seller")
    seller = seller if isinstance(seller, dict) else {}
    missing = [field for field in SELLER_REQUIRED if not seller.get(field)]
    address = seller.get("branchAddress")
    address = address if isinstance(address, dict) else {}
    missing += [f"branchAddress.{f}" for f in BRANCH_ADDRESS_REQUIRED if not address.get(f)]
    if missing:
        raise EtaAdapterError(
            "the receipt seller block is incomplete, and every field in it is the pharmacy's own "
            "registration data: " + ", ".join(missing)
        )
    block: dict[str, object] = {
        "rin": str(seller["rin"]),
        "companyTradeName": str(seller["companyTradeName"]),
        "branchCode": str(seller["branchCode"]),
        "branchAddress": {
            "country": str(address["country"]),
            "governate": str(address["governate"]),
            "regionCity": str(address["regionCity"]),
            "street": str(address["street"]),
            "buildingNumber": str(address["buildingNumber"]),
        },
        "deviceSerialNumber": str(seller["deviceSerialNumber"]),
        "activityCode": str(seller["activityCode"]),
    }
    if address.get("postalCode"):
        block["branchAddress"]["postalCode"] = str(address["postalCode"])
    if seller.get("syndicateLicenseNumber"):
        block["syndicateLicenseNumber"] = str(seller["syndicateLicenseNumber"])
    return block


def _line_document(index: int, line: dict, sub_type: str, send_rate: bool) -> dict:
    label = str(line.get("description") or f"line {index}")
    # itemCode is mandatory in ETA's schema, so a line always carries one: the catalogue's code, its
    # internal reference, and only as a last resort the line's own position. Nothing here refuses
    # the line - the authority decides what it makes of a code, not the builder on the way to
    # the printer.
    item_code = str(line.get("item_code") or line.get("internal_code") or f"LINE{index}")
    code_type = eta_item_type(line.get("code_type"), item_code)
    quantity = _money(line.get("quantity"))
    unit_price = _money(line.get("unit_price"))
    line_total = _money(line.get("line_total"))
    tax_amount = _money(line.get("tax_amount") or 0)
    tax_rate = _money(line.get("tax_rate") or 0)

    # THE NET COMES FROM THE CALLER, AND THIS IS THE ONLY PLACE IT IS CHECKED (patch 20).
    # ETA's line is net-of-tax in unitPrice and netSale, and tax-inclusive in total
    # (documents/receipt-v1-2: total is the line "after adding all pricing items, taxes"), so the
    # retail price the invoice stores has to be split before it gets here. The split lives in
    # ereceipt_service._vat_split, which derives the tax as the REMAINDER so net + tax is exact for
    # every amount. Computing the net here instead would make the check below compare three numbers
    # this function had itself derived - a tautology dressed as a guard - so it is deliberately not
    # done here: a caller that hands over a net which does not add up still fails, loudly.
    net_sale = (
        _money(line.get("net_total"))
        if line.get("net_total") is not None
        else (quantity * unit_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    )
    unit_price_net = (
        _money(line.get("unit_price_net")) if line.get("unit_price_net") is not None else unit_price
    )
    if abs((net_sale + tax_amount) - line_total) > Decimal("0.01"):
        raise EtaAdapterError(
            f"line {index} ({label}) does not add up: net {net_sale} plus tax {tax_amount} is "
            f"{net_sale + tax_amount}, but line_total is {line_total}"
        )
    if send_rate:
        # Half-up, the money rule (docs/money-rounding.md). The tolerance below absorbs
        # one piastre, so the mode can never decide pass or fail here - which is exactly
        # why it has to be named: the number in the refusal is read by a person.
        expected = (net_sale * tax_rate / Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if abs(expected - tax_amount) > Decimal("0.01"):
            raise EtaAdapterError(
                f"line {index} ({label}) tax is inconsistent: {tax_rate}% of {net_sale} is "
                f"{expected}, but tax_amount is {tax_amount}"
            )

    taxable: dict[str, object] = {
        "taxType": str(line.get("tax_type") or "T1"),
        "amount": tax_amount,
        "subType": sub_type,
    }
    if send_rate:
        taxable["rate"] = tax_rate

    return {
        # Mandatory in ETA's schema and separate from the registered GS1/EGS code: it is our
        # own reference back to the product. Falling back to the item code keeps the document
        # valid, but it means that where the two differ the authority receives the item code
        # and the pharmacy's own product numbering is not on the receipt.
        "internalCode": str(line.get("internal_code") or item_code)[:50],
        "description": label[:500],
        "itemType": code_type,
        "itemCode": item_code[:100],
        "unitType": str(line.get("unit_type") or "EA"),
        "quantity": quantity,
        # Net of tax, as the schema means it. totalSale is the line "considering quantity and unit
        # price", and with no line discount that is the net line; the authority's own examples do
        # not multiply out (17.12345 x 17.12345 is not 425.12345), and on a three-unit line no
        # finite unitPrice multiplies back to the cent, so the exact figure is netSale and unitPrice
        # carries four decimals beside it.
        "unitPrice": unit_price_net,
        "netSale": net_sale,
        "totalSale": net_sale,
        "total": line_total,
        # `sign` is not a request field: ETA derives 1 or -1 from the document type.
        "taxableItems": [taxable],
    }


def build_receipt(
    payload: dict, *, uuid: str, previous_uuid: str, reference_old_uuid: str | None = None
) -> dict:
    """The ETA receipt document, from the stored payload and the device chain.

    ONE builder with two callers: the outbox calls it at issue to compute the receipt's uuid,
    and the adapter calls it at send to submit. That is what makes the bytes hashed at issue
    and the bytes hashed at send identical by construction rather than by a test someone can
    delete. The chain is an argument, never ambient state, so the two callers cannot disagree
    about which previous receipt applied, and a missing value is an error rather than a default.

    The body is ETA's own document shape for Receipt v1.2 (and Return Receipt v1.2), not this
    product's payload shape. That distinction is the whole point: a body shaped like the
    payload is accepted by nothing and rejected by the authority on every drain.
    """
    if uuid is None or previous_uuid is None:
        raise EtaAdapterError(
            "build_receipt needs the uuid and the previous uuid; a missing chain is not a default"
        )
    lines = payload.get("lines")
    if not isinstance(lines, list) or not lines:
        raise EtaAdapterError("a receipt needs at least one line")

    kind = _document_kind(payload)
    is_return = kind != "receipt"
    header: dict[str, object] = {
        "dateTimeIssued": _utc_stamp(payload.get("issued_at")),
        "receiptNumber": str(
            payload.get("invoice_number") or payload.get("credit_note_number") or ""
        ),
        "uuid": uuid,
        "previousUUID": previous_uuid,
        "currency": str(payload.get("currency_code") or "EGP"),
        "exchangeRate": Decimal("0"),
    }
    if not header["receiptNumber"]:
        raise EtaAdapterError(
            "the payload has no receipt number; it is mandatory and unique per branch"
        )

    if kind == "return_receipt":
        original = payload.get("original")
        original = original if isinstance(original, dict) else {}
        reference = original.get("eta_uuid") or payload.get("original_eta_uuid")
        if not reference:
            raise EtaAdapterError(
                "this return has no reference to the original sale receipt yet; hold it until that "
                "receipt reaches a valid state rather than issuing it with an empty reference"
            )
        header["referenceUUID"] = str(reference)
    elif kind == "return_without_reference":
        original = payload.get("original")
        original = original if isinstance(original, dict) else {}
        header["documentUseReason"] = str(
            payload.get("documentUseReason") or original.get("documentUseReason") or "B"
        )
        sales_issued = original.get("sales_issued_at") or payload.get("sales_issued_at")
        if not sales_issued:
            raise EtaAdapterError(
                "a Return Receipt Without Reference must state when the original sale happened "
                "(salesIssuedDateTime); it is mandatory for this document type"
            )
        header["salesIssuedDateTime"] = _utc_stamp(sales_issued)

    if reference_old_uuid is not None:
        # A re-issue of an Invalid receipt names the document it replaces. It is a separate field
        # from previousUUID: previousUUID is the chain position, referenceOldUUID is the repair.
        header["referenceOldUUID"] = reference_old_uuid

    item_data: list[dict] = []
    total_sales = Decimal("0")
    net_amount = Decimal("0")
    total_amount = Decimal("0")
    tax_totals: dict[str, Decimal] = {}
    for index, line in enumerate(lines, start=1):
        if not isinstance(line, dict):
            raise EtaAdapterError(f"line {index} is not an object")
        # Medicines are exempt, not zero-rated: exempt is V003 with a zero amount, while V001 is
        # the zero rate for exports. When the line does not name a category its own money decides.
        stated = line.get("tax_category")
        if isinstance(stated, dict) and stated.get("sub_type"):
            sub_type = str(stated["sub_type"])
            send_rate = bool(stated.get("rate", _money(line.get("tax_rate") or 0) > 0))
        elif isinstance(stated, str) and stated.strip():
            sub_type = stated.strip()
            send_rate = _money(line.get("tax_rate") or 0) > 0
        elif _money(line.get("tax_amount") or 0) == 0:
            sub_type, send_rate = "V003", False
        else:
            sub_type, send_rate = "V009", True

        item = _line_document(index, line, sub_type, send_rate)
        item_data.append(item)
        total_sales += _money(item["totalSale"])
        net_amount += _money(item["netSale"])
        total_amount += _money(item["total"])
        tax_code = str(item["taxableItems"][0]["taxType"])
        tax_totals[tax_code] = tax_totals.get(tax_code, Decimal("0")) + _money(
            item["taxableItems"][0]["amount"]
        )

    totals = payload.get("totals")
    if isinstance(totals, dict) and totals.get("total") not in (None, ""):
        stated_total = _money(totals["total"])
        if abs(stated_total - total_amount) > Decimal("0.01"):
            raise EtaAdapterError(
                f"the receipt does not add up: the invoice total is {stated_total} but its lines "
                f"sum to {total_amount}. If that difference is an invoice-level discount, the "
                "payload must also say whether tax was charged on the discounted amount."
            )

    buyer = payload.get("buyer")
    if not isinstance(buyer, dict) or not buyer.get("type"):
        # A walk-in pharmacy customer: a natural person, no id needed below ETA's configured
        # threshold (a setting, not a figure in the law, so it is never hard-coded here).
        threshold = Decimal(str(get_settings().eta_national_id_threshold))
        if total_amount >= threshold:
            raise EtaAdapterError(
                f"a sale of {threshold} EGP or more to a person needs the buyer's national ID"
            )
        buyer = {"type": "P"}

    return {
        "header": header,
        "documentType": {
            "receiptType": (
                "RWR" if kind == "return_without_reference" else ("r" if is_return else "s")
            ),
            "typeVersion": "1.2",
        },
        "seller": _seller_block(payload),
        "buyer": dict(buyer),
        "itemData": item_data,
        "totalSales": total_sales,
        "netAmount": net_amount,
        "totalAmount": total_amount,
        "taxTotals": [{"taxType": code, "amount": amount} for code, amount in tax_totals.items()],
        "paymentMethod": str(payload.get("payment_method") or "C"),
    }


#: How long the drain waits before trying a document again after the device failed to authenticate.
#: The first attempt after a fault waits a minute, then two, four, and so on up to an hour, where it
#: stays. A credential fault is a human problem: the row keeps retrying so a fixed key heals the
#: queue on its own, but a wrong key must not be sent to ETA's identity service at drain cadence.
#:
#: This schedule applies to the CREDENTIAL faults ONLY, and that is deliberate: do not fold the
#: other adapter faults into it. A chain hole, a uuid that no longer hashes to itself, or a row
#: carrying the internal payload instead of a document sends NOTHING to ETA, so there is nothing to
#: hammer and no reason to wait an hour. Worse, a chain hole clears by itself when the document
#: before it submits earlier in the same drain, so backing it off would delay a receipt that was
#: about to become submittable. The rule being enforced is "do not send bad credentials to a
#: government endpoint repeatedly", and a fault that makes no request cannot break it.
CONFIG_FAULT_BACKOFF_START_SECONDS = 60
CONFIG_FAULT_BACKOFF_MAX_SECONDS = 3600


def config_fault_backoff_seconds(consecutive_faults: int) -> int:
    """Seconds to wait after `consecutive_faults` credential faults (1 = first one, a minute)."""
    if consecutive_faults <= 1:
        return CONFIG_FAULT_BACKOFF_START_SECONDS
    exponent = min(consecutive_faults - 1, 16)  # 2**16 minutes is already past the cap
    return min(CONFIG_FAULT_BACKOFF_START_SECONDS * 2**exponent, CONFIG_FAULT_BACKOFF_MAX_SECONDS)


class EtaAdapterError(Exception):
    """Raised when a submission cannot be built/signed/sent (worker marks failed)."""


class EtaRejectedError(EtaAdapterError):
    """The authority refused the document at submission.

    Permanent. The payload has to change before it can succeed, so resubmitting it as-is is
    not effort, it is noise: the same bytes with the same uuid would be refused every fifteen
    minutes forever. The outbox parks this as `rejected`.
    """


class EtaRetryableError(EtaAdapterError):
    """Throttled, or the authority is temporarily unavailable. The same bytes may succeed."""

    def __init__(self, message: str, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class EtaUnknownOutcomeError(EtaAdapterError):
    """The submission may or may not have landed.

    The one case where a blind resubmit can put a second document at the authority. It is a
    separate type so the outbox can record it as its own state instead of calling it a
    failure, and the uuid is deterministic, so the next attempt can ask the authority whether
    the receipt exists before sending anything.
    """


def build_or_reason(
    payload: dict, *, uuid: str, previous_uuid: str, reference_old_uuid: str | None = None
) -> tuple[dict | None, str | None]:
    """`build_receipt`, with a failure returned as a reason instead of raised.

    The outbox calls this INSIDE the sale transaction, after the money has been taken and the
    medicine has left the shelf. A tax-document problem must never undo that: the sale completes,
    the receipt prints, and the queued document is marked unsubmittable with a reason a pharmacist
    can read. A builder that raises is a builder that can stop a sale, so this is the only way the
    sale path is allowed to call it.
    """
    try:
        return (
            build_receipt(
                payload,
                uuid=uuid,
                previous_uuid=previous_uuid,
                reference_old_uuid=reference_old_uuid,
            ),
            None,
        )
    except EtaAdapterError as exc:
        return None, str(exc)
    except Exception as exc:  # noqa: BLE001 - a builder bug must not cost a sale either
        logger.exception("the e-receipt document could not be built")
        return None, f"the receipt document could not be built: {type(exc).__name__}: {exc}"


def _canonical(payload: dict[str, object]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class LocalSimulatorEtaAdapter:
    """Offline stand-in for the ETA e-receipt API used in dev/test."""

    is_simulator = True

    def sign(self, payload: dict[str, object]) -> str:
        # Deterministic stand-in for the X.509 seal (NOT a real signature).
        digest = hashlib.sha256(_canonical(payload).encode("utf-8")).digest()
        return "SIM-SEAL:" + base64.b64encode(digest).decode("ascii")

    def submit(self, *, signed_payload: str, payload: dict[str, object]) -> EtaSubmissionResult:
        # A real adapter would OAuth2 + POST /receiptsubmissions here. The
        # simulator derives a stable UUID from the invoice so re-submits are
        # idempotent-looking, and builds the verification QR the receipt prints.
        # The uuid is OURS, not the authority's: ETA requires the taxpayer to compute it from
        # the receipt. The simulator therefore echoes the uuid the document already carries,
        # and only invents one for a document built without it (the legacy send-time path).
        header = payload.get("header") if isinstance(payload, dict) else None
        issued = header.get("uuid") if isinstance(header, dict) else None
        eta_uuid = issued or str(
            uuid.uuid5(uuid.NAMESPACE_URL, "eta:" + str(payload.get("invoice_id", "")))
        )
        qr_data = f"https://eta.gov.eg/receipts/{eta_uuid}"
        return EtaSubmissionResult(eta_uuid=eta_uuid, qr_data=qr_data, accepted=True)

    def fetch_receipt(self, *, eta_uuid: str) -> EtaReceiptVerdict:
        """The simulator's verdict. It is a stand-in, not a scenario generator.

        It reports Valid for anything it accepted, and it says so with `simulated=True` so a
        caller can label it. The Invalid path is exercised by tests that stub this method -
        which is honest: a simulator that invented invalid receipts would be inventing the
        authority's judgement, and the whole point of the state is that it comes from them.
        """
        return EtaReceiptVerdict(status="Valid", reasons=(), simulated=True)


class HttpEtaAdapter:
    """Real ETA adapter — not wired until credentials exist (pending)."""

    is_simulator = False

    def sign(
        self, payload: dict[str, object]
    ) -> str:  # pragma: no cover - not reachable without creds
        raise EtaAdapterError("ETA credentials (X.509 seal) are not configured — pending.")

    def submit(
        self, *, signed_payload: str, payload: dict[str, object]
    ) -> EtaSubmissionResult:  # pragma: no cover
        raise EtaAdapterError("ETA credentials (client_id/secret) are not configured — pending.")

    def fetch_receipt(self, *, eta_uuid: str) -> EtaReceiptVerdict:  # pragma: no cover
        raise EtaAdapterError(
            "ETA credentials (client_id/secret) are not configured — pending; Get Receipt "
            "Details cannot be asked, so no receipt can be marked valid here."
        )


class UnconfiguredEtaAdapter:
    """No credentials and no development flag: nothing is sent, nothing is claimed.

    It exists so the drain stays robust rather than aborting on an exception from get_adapter(),
    and it reports is_simulator=True so the production fail-closed gate refuses it exactly as it
    refuses the simulator. Its methods raise, so even in development a row is marked failed with a
    reason instead of being quietly "accepted" by something that never spoke to the authority.
    """

    is_simulator = True

    def __init__(self, reason: str | None = None) -> None:
        self._reason = reason or (
            "no ETA e-receipt credentials are configured and the local simulator is not enabled; "
            "nothing was submitted. Set the eta_* settings and the keystore secrets for a real "
            "submission, or compliance_simulator_enabled=true in a development build only."
        )

    @property
    def reason(self) -> str:
        """Why nothing can be submitted, in the words the operator has to act on."""
        return self._reason

    def _refuse(self) -> None:
        raise EtaAdapterError(self._reason)

    def sign(self, payload: dict[str, object]) -> str:
        self._refuse()

    def submit(self, *, signed_payload: str, payload: dict[str, object]) -> EtaSubmissionResult:
        self._refuse()

    def fetch_receipt(self, *, eta_uuid: str) -> EtaReceiptVerdict:
        self._refuse()


def adapter_is_simulated() -> bool:
    """True unless a real adapter can be selected.

    The old rule was "simulate unless a client id is present", which fails in the direction that
    looks fine: a missing field silently produced a simulator that accepts everything. The rule now
    is that a real credential selects the real adapter, and the simulator requires an explicit
    development flag, so its absence is the production default.
    """
    settings = get_settings()
    if getattr(settings, "eta_client_id", None):
        return False
    return bool(getattr(settings, "compliance_simulator_enabled", False))


def get_adapter() -> LocalSimulatorEtaAdapter | HttpEtaAdapter | UnconfiguredEtaAdapter:
    settings = get_settings()
    if getattr(settings, "eta_client_id", None):
        # Imported here so the module stays importable without the transport's dependencies.
        from pharmaos_api.services.compliance.eta_http_adapter import (
            EtaConfigError,
            HttpEtaAdapter,
            credentials_from_settings,
        )

        try:
            return HttpEtaAdapter(credentials_from_settings(settings))
        except EtaConfigError as exc:
            # Half a credential is a configuration fault, and it must not abort the drain: the
            # adapter still refuses, and the row's last_error carries the exact missing names.
            return UnconfiguredEtaAdapter(str(exc))
    if bool(getattr(settings, "compliance_simulator_enabled", False)):
        return LocalSimulatorEtaAdapter()
    return UnconfiguredEtaAdapter()


#: What the drain would really use for an e-receipt. Three states, because two cannot tell a
#: provisioned adapter from no adapter at all: "not the simulator" is true of both, and the second
#: cannot submit a single receipt. The two configured words are the ones the rest of the product
#: already shows (operational_health.service_state, the system-health screen, first-run readiness).
ADAPTER_SIMULATOR = "simulator"
ADAPTER_CONFIGURED = "credentials_configured"
ADAPTER_UNCONFIGURED = "unconfigured"


@dataclass(frozen=True)
class AdapterState:
    """The adapter ``get_adapter()`` selects, described instead of selected twice.

    ``can_submit`` is about configuration, never about the authority's verdict: a configured
    adapter still has to be accepted by ETA on the day. ``fail_closed`` says whether the
    production gate refuses this adapter, which is the adapter's own ``is_simulator`` flag and not
    the same question as ``can_submit``: an unconfigured adapter cannot submit and is refused by
    the gate, while a configured one is neither.
    """

    mode: str
    can_submit: bool
    reason: str | None = None
    fail_closed: bool = False


def adapter_state() -> AdapterState:
    """Which adapter would run, and whether it can submit anything at all.

    Derived from the selection itself rather than from the settings a second time, so the answer
    cannot drift from what the drain gets.
    """
    adapter = get_adapter()
    # Order matters: UnconfiguredEtaAdapter reports is_simulator=True so the production fail-closed
    # gate refuses it exactly as it refuses the simulator, but it is NOT the simulator - nothing is
    # signed, accepted or claimed by a stand-in; nothing is sent at all.
    if isinstance(adapter, UnconfiguredEtaAdapter):
        return AdapterState(ADAPTER_UNCONFIGURED, False, adapter.reason, fail_closed=True)
    if adapter.is_simulator:
        return AdapterState(
            ADAPTER_SIMULATOR,
            False,
            "the local ETA simulator is enabled; a receipt it marks accepted never reached the "
            "authority",
            fail_closed=True,
        )
    return AdapterState(ADAPTER_CONFIGURED, True, None)
