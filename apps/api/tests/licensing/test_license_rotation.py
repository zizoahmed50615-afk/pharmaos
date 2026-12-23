"""Key rotation (P4 §2): a build that trusts a SET of kids, addressed by kid.

The defect these tests pin down: the build held one public key plus a kid set
that could only ever contain that one kid. A second kid in the set passed the
membership check and then failed as `bad_signature`, so rotating the signing key
either stranded every existing licence or shipped a build whose kid set lied.

Every assertion here is about a licence file on disk — the bytes a customer
holds — not about an internal function agreeing with itself.
"""

from datetime import UTC, datetime, timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from pharmaos_api.errors import ErrorCode
from pharmaos_api.licensing.canonical import canonical_json_bytes, loads_strict
from pharmaos_api.licensing.errors import LicensingError
from pharmaos_api.licensing.keyring import LicenseKeyRing
from pharmaos_api.licensing.payload import (
    LicensePayloadV1,
    parse_license_file,
    sign_payload,
    verify_stored_payload,
)
from pharmaos_api.licensing.revocation import (
    RevocationPayloadV1,
    parse_revocation_notice,
    sign_revocation_notice,
)
from pharmaos_api.licensing import vendor_key
from pharmaos_api.licensing.vendor_key import vendor_accepted_kids, vendor_key_ring
from tests.licensing.helpers import TEST_HWID, make_license

OLD_KID = "oldkid01"
NEW_KID = "newkid02"
FIXED_ISSUED = datetime(2026, 12, 17, 9, 0, 0, tzinfo=UTC)
FIXED_UNTIL = datetime(2027, 12, 17, 9, 0, 0, tzinfo=UTC)


def _pair() -> tuple[Ed25519PrivateKey, Ed25519PrivateKey]:
    return Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()


def _rotating_ring(old: Ed25519PrivateKey, new: Ed25519PrivateKey) -> LicenseKeyRing:
    """The build shipped at rotation time: trusts the retiring and the next kid."""
    return LicenseKeyRing({OLD_KID: old.public_key(), NEW_KID: new.public_key()})


def _fixed_payload() -> LicensePayloadV1:
    return LicensePayloadV1(
        schema_version=1,
        license_id="LIC-2026-000007",
        customer="صيدلية النور",
        hwid=TEST_HWID,
        issued_at=FIXED_ISSUED,
        valid_until=FIXED_UNTIL,
        kind="subscription",
        features=["pos"],
    )


def test_signed_surface_is_unchanged_by_this_work() -> None:
    """The bytes a customer's file signs are byte-identical to before rotation
    support existed. If this literal ever changes, every licence in the field
    stops verifying — that is the compatibility promise, asserted."""
    expected = (
        '{"customer":"صيدلية النور","features":["pos"],"hwid":"PHAR-AAAA-BBBB-CCCC-DDDD",'
        '"issued_at":"2026-12-17T09:00:00Z","kind":"subscription","license_id":"LIC-2026-000007",'
        '"schema_version":1,"valid_until":"2027-12-17T09:00:00Z"}'
    )
    assert canonical_json_bytes(_fixed_payload().to_canonical_dict()).decode() == expected


def test_licence_signed_by_current_kid_verifies_in_build_trusting_both() -> None:
    old, new = _pair()
    raw = make_license(old, license_id="LIC-2026-000001", kid=OLD_KID)
    container = parse_license_file(raw, keys=_rotating_ring(old, new))
    assert container.kid == OLD_KID
    assert container.payload.license_id == "LIC-2026-000001"


def test_licence_signed_by_next_kid_verifies_in_the_same_build() -> None:
    """Forward rotation: the build that ships trusting both kids must accept a
    file signed by the new one, otherwise step 2 of a rotation is impossible."""
    old, new = _pair()
    raw = make_license(new, license_id="LIC-2026-000002", kid=NEW_KID)
    container = parse_license_file(raw, keys=_rotating_ring(old, new))
    assert container.kid == NEW_KID


def test_unknown_kid_is_refused_as_unknown_kid_not_as_a_corrupt_file() -> None:
    """A file from a build we do not trust and a damaged file are different
    conversations for support, so they carry different reasons."""
    old, new = _pair()
    stranger = Ed25519PrivateKey.generate()
    raw = make_license(stranger, license_id="LIC-2026-000003", kid="thirdkid")
    with pytest.raises(LicensingError) as excinfo:
        parse_license_file(raw, keys=_rotating_ring(old, new))
    assert excinfo.value.code == ErrorCode.LICENSE_INVALID_SIGNATURE
    assert excinfo.value.reason == "unknown_kid"


def test_kid_in_the_header_cannot_be_borrowed_from_a_trusted_key() -> None:
    """Re-labelling a file with a trusted kid must not help: the signature is
    checked with the key that kid addresses."""
    old, new = _pair()
    stranger = Ed25519PrivateKey.generate()
    document = loads_strict(make_license(stranger, license_id="LIC-2026-000004", kid="thirdkid"))
    document["kid"] = NEW_KID
    with pytest.raises(LicensingError) as excinfo:
        parse_license_file(canonical_json_bytes(document), keys=_rotating_ring(old, new))
    assert excinfo.value.reason == "bad_signature"


def test_retiring_a_kid_stops_its_licences_which_is_why_the_ledger_gates_it() -> None:
    """Stated as a test because it is the risk in step 3 of a rotation: once the
    old kid leaves the set, its files stop opening. The vendor ledger's
    retire-check is what must say 'no live licence depends on it' first."""
    old, new = _pair()
    raw = make_license(old, license_id="LIC-2026-000005", kid=OLD_KID)
    after_retirement = LicenseKeyRing({NEW_KID: new.public_key()})
    with pytest.raises(LicensingError) as excinfo:
        parse_license_file(raw, keys=after_retirement)
    assert excinfo.value.reason == "unknown_kid"


def test_two_kid_set_with_a_single_key_is_refused_instead_of_misreported() -> None:
    """The old wiring: `accepted_kids` with two entries and one key. It used to
    look like it accepted both kids and reported `bad_signature` for the second
    one. It is now refused as a wiring error, because that shape is a lie."""
    old, new = _pair()
    raw = make_license(new, license_id="LIC-2026-000006", kid=NEW_KID)
    with pytest.raises(LicensingError) as excinfo:
        parse_license_file(
            raw, public_key=old.public_key(), accepted_kids=frozenset({OLD_KID, NEW_KID})
        )
    assert excinfo.value.code == ErrorCode.LICENSE_STATE_ERROR
    assert excinfo.value.reason == "key_ring_required"


def test_single_kid_single_key_still_works_unchanged() -> None:
    """Every existing caller that passes one key and one kid keeps its behaviour."""
    old, _ = _pair()
    raw = make_license(old, license_id="LIC-2026-000008", kid=OLD_KID)
    container = parse_license_file(
        raw, public_key=old.public_key(), accepted_kids=frozenset({OLD_KID})
    )
    assert container.kid == OLD_KID


def test_empty_key_set_licenses_nobody() -> None:
    with pytest.raises(LicensingError) as excinfo:
        LicenseKeyRing({})
    assert excinfo.value.reason == "vendor_key_not_baked"


def test_non_ed25519_key_is_refused_at_construction() -> None:
    with pytest.raises(LicensingError) as excinfo:
        LicenseKeyRing({OLD_KID: "not-a-key"})  # type: ignore[dict-item]
    assert excinfo.value.reason == "vendor_key_not_ed25519"


def test_stored_payload_resolves_the_key_by_the_row_kid() -> None:
    """Boot re-verification reads payload+signature+kid from license_state; a row
    whose kid the build no longer trusts must read as unknown_kid, not as tamper."""
    old, new = _pair()
    raw = make_license(old, license_id="LIC-2026-000009", kid=OLD_KID)
    document = loads_strict(raw)
    ring = _rotating_ring(old, new)
    verified = verify_stored_payload(
        document["payload"], document["signature"], kid=OLD_KID, keys=ring
    )
    assert verified.license_id == "LIC-2026-000009"
    with pytest.raises(LicensingError) as excinfo:
        verify_stored_payload(document["payload"], document["signature"], kid="gonekid", keys=ring)
    assert excinfo.value.reason == "unknown_kid"


def test_revocation_notice_from_either_trusted_kid_is_accepted() -> None:
    """Revocation travels the same container as a licence, so it must rotate the
    same way: a notice signed by the retiring kid still stops a device that was
    licensed by it."""
    old, new = _pair()
    ring = _rotating_ring(old, new)
    for kid, key in ((OLD_KID, old), (NEW_KID, new)):
        payload = RevocationPayloadV1(
            schema_version=1,
            license_id="LIC-2026-000010",
            hwid=TEST_HWID,
            revoked_at=FIXED_ISSUED + timedelta(days=30),
            reason="refund",
            note="",
        )
        notice = parse_revocation_notice(
            sign_revocation_notice(payload, private_key=key, kid=kid), keys=ring
        )
        assert notice.kid == kid


def test_revocation_notice_from_an_unknown_kid_is_refused() -> None:
    old, new = _pair()
    stranger = Ed25519PrivateKey.generate()
    payload = RevocationPayloadV1(
        schema_version=1,
        license_id="LIC-2026-000011",
        hwid=TEST_HWID,
        revoked_at=FIXED_ISSUED,
        reason="fraud",
        note="",
    )
    notice_bytes = sign_revocation_notice(payload, private_key=stranger, kid="thirdkid")
    with pytest.raises(LicensingError) as excinfo:
        parse_revocation_notice(notice_bytes, keys=_rotating_ring(old, new))
    assert excinfo.value.reason == "unknown_kid"


def test_the_baked_ring_carries_the_vendor_key_and_nothing_we_hold() -> None:
    """THE BAKED STATE, and it used to be the opposite.

    Until 23 Dec 2026 this test asserted the map was EMPTY, and before that it asserted the ring
    contained
    2b5c2c97 - a development keypair - which made the bug a requirement. The vendor keypair exists
    now, so the
    assertions are the two that still matter: the ring carries the named vendor kid, and it carries
    no kid we
    hold. A kid the build does not carry is refused as unknown_kid rather than falling back to
    another key.
    """
    from dev_keys import DEV_KIDS

    assert vendor_key.VENDOR_KID in vendor_key.VENDOR_LICENSE_PUBLIC_KEYS
    assert vendor_accepted_kids() == frozenset(vendor_key.VENDOR_LICENSE_PUBLIC_KEYS)
    assert not vendor_accepted_kids() & DEV_KIDS
    ring = vendor_key_ring()
    assert vendor_key.VENDOR_KID in ring
    with pytest.raises(LicensingError) as excinfo:
        ring.resolve("thirdkid")
    assert excinfo.value.reason == "unknown_kid"


def test_the_development_key_is_declared_dev_only() -> None:
    """The keys we hold still exist, for a development process to trust explicitly - never baked.

    The expected set is spelled out here rather than inferred, so that adding a third development
    key
    is a decision someone makes in two places and not a silent drift: devtools/dev_keys.py gained
    the
    sandbox issuer's key (1dfa6b0b) on 19 Dec and this assertion still expected one key, which is
    how
    the suite went red on a file that was correct.
    """
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "devtools"))
    from dev_keys import DEV_KIDS, DEV_LICENSE_PUBLIC_KEYS

    from pharmaos_api.licensing.trust_policy import HELD_KIDS

    assert set(DEV_LICENSE_PUBLIC_KEYS) == {"2b5c2c97", "1dfa6b0b"}
    assert set(DEV_LICENSE_PUBLIC_KEYS) <= DEV_KIDS
    assert not set(DEV_LICENSE_PUBLIC_KEYS) & set(vendor_key.VENDOR_LICENSE_PUBLIC_KEYS)
    # THE RUNTIME'S COPY OF THIS SET, and the only reason it exists twice: trust_policy.py has to
    # stay
    # dependency-free so a gate can run it without the API's packages, and dev_keys.py has to stay
    # outside the
    # package so no wheel carries it. A key added to one and not the other is red here rather than
    # silent.
    assert HELD_KIDS == DEV_KIDS
