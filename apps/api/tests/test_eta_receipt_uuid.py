"""The receipt uuid is ETA's own procedure, and it is the product's own number.

ETA's Receipt Issuance FAQ, "How to generate receipt UUID?", steps 5-7: hash the normalized
serialized receipt with SHA256, convert the digest to a 64-character hexadecimal string, and use
that as the receipt UUID. Core-fields validation rule 22 says the same thing from the other side:
the document UUID is a 64-character string that is a valid hash of the serialized receipt with all
content excluding the UUID itself.

So this file pins three properties of eta_canonical.receipt_uuid, because each one has a failure
that would otherwise be invisible until a pharmacy's every sale was rejected:

  * the shape - 64 lowercase hex characters, not a dashed UUID;
  * independence from the field it replaces - emptying header.uuid and re-hashing gives the same
    value, which is what makes the recompute at send time agree with the hash at issue;
  * sensitivity to content - one character anywhere else changes the value, which is what makes
    two different receipts unable to share a uuid.

The value itself is not pinned: a golden hash would pin this implementation rather than ETA's
procedure, and the whole point of the three properties is that they hold for any correct one.
"""

from __future__ import annotations

import re

from pharmaos_api.services.compliance import eta_canonical

HEX64 = re.compile(r"^[0-9a-f]{64}$")

DOCUMENT = {
    "header": {
        "uuid": "",
        "receiptNumber": "ZHFGG221",
        "dateTimeIssued": "2022-02-03T00:00:00Z",
        "previousUUID": "",
    },
    "documentType": {"type": "R", "version": "1.2"},
    "seller": {"rin": "200173707", "branchCode": "0"},
    "totalAmount": "12.50",
    "itemData": [{"internalCode": "1", "quantity": "1", "amount": "12.50"}],
}


def test_the_uuid_is_sixty_four_lowercase_hex_characters() -> None:
    """Rule 22's shape. A dashed uuid4/uuid5 is 36 characters and is a different field."""
    value = eta_canonical.receipt_uuid(DOCUMENT)
    assert HEX64.match(value), value
    assert len(value) == 64


def test_the_hash_ignores_the_uuid_field_it_replaces() -> None:
    """Issue and send must compute the same number.

    At issue the field is empty; at send time the stored document carries the uuid that was
    assigned. If the field took part in the hash, the recompute at send time would never match -
    and the drain would refuse every document as tampered, which is a loud failure, or (worse, if
    the comparison were dropped) submit a number that is not the hash of what it sends.
    """
    empty = eta_canonical.receipt_uuid(DOCUMENT)
    filled = dict(DOCUMENT, header=dict(DOCUMENT["header"], uuid=empty))
    assert eta_canonical.receipt_uuid(filled) == empty


def test_one_character_anywhere_changes_the_uuid() -> None:
    """Two receipts that differ at all are two documents, and the authority keys on this."""
    base = eta_canonical.receipt_uuid(DOCUMENT)

    amount_changed = dict(DOCUMENT, totalAmount="12.51")
    number_changed = dict(DOCUMENT, header=dict(DOCUMENT["header"], receiptNumber="ZHFGG222"))

    assert eta_canonical.receipt_uuid(amount_changed) != base
    assert eta_canonical.receipt_uuid(number_changed) != base


def test_the_decimal_text_is_hashed_exactly_as_it_is_written() -> None:
    """10.50 and 10.5 are the same number and different documents.

    ETA's serialization rules take values exactly as they appear, so the uuid must too: a
    formatter that normalised the decimal would silently change every receipt's number.
    """
    trailing_zero = dict(DOCUMENT, totalAmount="10.50")
    trimmed = dict(DOCUMENT, totalAmount="10.5")
    assert eta_canonical.receipt_uuid(trailing_zero) != eta_canonical.receipt_uuid(trimmed)
