"""ETA's canonical form and the receipt uuid, in one place with one implementation.

The authority re-validates the receipt's uuid server-side: rule 22 requires a 64-character
hash of the serialized receipt with the uuid itself emptied. Two things follow, and both are
the reason this module exists rather than a private helper in the adapter:

  - the canonical form is not sorted-key JSON. Property order is the document's own order,
    names are uppercased, and numeric literals keep their exact source text, because 10.50
    becoming 10.5 changes the hash;
  - the bytes hashed at issue and the bytes hashed at send must be the same bytes. One
    implementation with two callers makes that true by construction; two implementations
    make it true until someone edits one of them.

Copied from the verified primitives module the ETA agent produced against the published
specification, not re-derived here.
"""

import copy
import hashlib
import json
from decimal import Decimal
from typing import Any


def canonicalize(value: Any) -> str:
    """Serialize a document or batch into ETA's canonical form.

    Input must already preserve raw number text (see load_json). Property order is the
    input order; ETA's fixture shows document order, not alphabetical.
    """
    if isinstance(value, dict):
        out: list[str] = []
        for key, item in value.items():
            name = '"' + str(key).upper() + '"'
            out.append(name)
            if isinstance(item, list):
                # JSON: after the array's own name, the name is repeated before every
                # element, because JSON array elements carry no name of their own.
                for element in item:
                    out.append(name)
                    out.append(canonicalize(element))
            else:
                out.append(canonicalize(item))
        return "".join(out)
    if isinstance(value, list):
        return "".join(canonicalize(item) for item in value)
    if isinstance(value, bool):
        return '"' + ("true" if value else "false") + '"'
    if value is None:
        return '""'
    return '"' + str(value) + '"'


def dumps_document(value: Any) -> str:
    """Serialize a receipt document for storage, keeping decimal text exactly.

    This is the storage half of the same rule `canonicalize` enforces: a Decimal is written as
    the literal it is (114.00), never as a JSON float (114.0), because the uuid is the hash of
    this text. `json.dumps` cannot do it: it raises TypeError on a Decimal, and the obvious
    `default=float` would change the number and with it every receipt's uuid.
    """
    if isinstance(value, dict):
        return (
            "{"
            + ",".join(
                json.dumps(str(key), ensure_ascii=False) + ":" + dumps_document(item)
                for key, item in value.items()
            )
            + "}"
        )
    if isinstance(value, list):
        return "[" + ",".join(dumps_document(item) for item in value) + "]"
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, int):
        return str(value)
    return json.dumps(value, ensure_ascii=False)


def qr_content(
    *, uuid: str, date_time_issued_utc: str, total: str, rin: str, portal_base_url: str
) -> str:
    """The single-line string encoded into the QR printed on the receipt.

    Format from the Receipt Issuance FAQ: the portal's receipt page, the uuid, the issuance time in
    UTC, the total and the issuer's registration number. ETA returns no QR with a submission; the
    taxpayer builds it, so this is the one place its shape is defined.
    """
    return (
        f"{portal_base_url.rstrip('/')}/receipts/search/{uuid}"
        f"/share/{date_time_issued_utc}#Total:{total},IssuerRIN:{rin}"
    )


def load_json(text: str) -> Any:
    """Parse JSON keeping numeric literals as their original text."""
    return json.loads(text, parse_float=str, parse_int=str, object_pairs_hook=dict)


def canonical_bytes(value: Any) -> bytes:
    return canonicalize(value).encode("utf-8")


def sha256_hex(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


# ---------------------------------------------------------------------------
# Document identity
# ---------------------------------------------------------------------------


def receipt_uuid(receipt: dict) -> str:
    """Compute the receipt's own uuid, per ETA's stated procedure.

    `receipt` is the full receipt object. `header.uuid` is emptied before hashing and is
    not mutated. `header.previousUUID` must already hold the previous receipt's uuid from
    the same POS (empty string only for the first receipt that POS ever issues), and
    `header.referenceUUID` must be set for a return receipt.
    """
    payload = copy.deepcopy(receipt)  # values untouched, Decimals included
    header = payload.setdefault("header", {})
    header["uuid"] = ""
    return sha256_hex(payload)


def with_uuid(receipt: dict) -> dict:
    """Return a copy of the receipt with header.uuid filled in."""
    assigned = receipt_uuid(receipt)
    payload = copy.deepcopy(receipt)
    payload.setdefault("header", {})["uuid"] = assigned
    return payload


# ---------------------------------------------------------------------------
# QR content
# ---------------------------------------------------------------------------
