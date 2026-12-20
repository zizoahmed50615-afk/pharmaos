"""The issuance ledger, measured against a real Postgres.

Four things this file exists to prove, in the words of the launch brief:

  1. a token signed by kid N verifies in a build that trusts N and N+1;
  2. a token signed by an unknown kid is refused;
  3. a revoked licence stops working at the next check;
  4. a re-issue for a new hardware id leaves the old one recorded as superseded,
     not deleted.

The token half is proved through the API's OWN verifier (not a copy of it), so a
ledger record that the product could not open fails here.

Needs a Postgres: set PHARMAOS_LEDGER_TEST_DSN. Without it the file skips rather
than pretending.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

import pytest

from pharmaos_license_cli.ledger_db import IssuedLicence, LedgerDB, LedgerError

api_payload = pytest.importorskip(
    "pharmaos_api.licensing.payload", reason="the token proof needs the API package installed"
)
api_keyring = pytest.importorskip("pharmaos_api.licensing.keyring")

LicensePayloadV1 = api_payload.LicensePayloadV1
parse_license_file = api_payload.parse_license_file
sign_payload = api_payload.sign_payload
LicenseKeyRing = api_keyring.LicenseKeyRing

DSN = os.environ.get("PHARMAOS_LEDGER_TEST_DSN", "").strip()
pytestmark = pytest.mark.skipif(not DSN, reason="PHARMAOS_LEDGER_TEST_DSN is not set")

NOW = datetime(2026, 12, 17, 10, 0, 0, tzinfo=UTC)
KID_N = "kid00001"
KID_NEXT = "kid00002"
PHARMACY = "ph-01001234"
HWID_OLD = "PHAR-AAAA-BBBB-CCCC-DDDD"
HWID_NEW = "PHAR-EEEE-FFFF-1111-2222"


@pytest.fixture()
def ledger() -> LedgerDB:
    db = LedgerDB(DSN)
    import psycopg2

    conn = psycopg2.connect(DSN)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("DROP SCHEMA IF EXISTS license_ledger CASCADE")
    conn.close()
    db.migrate()
    return db


def _issue(db: LedgerDB, **overrides: object) -> IssuedLicence:
    kwargs: dict[str, object] = {
        "pharmacy_id": PHARMACY,
        "hardware_id": HWID_OLD,
        "kid": KID_N,
        "edition": "standard",
        "limits": {"devices": 1, "pos_terminals": 2},
        "expires_at": NOW + timedelta(days=365),
        "actor": "owner",
        "now": NOW,
    }
    kwargs.update(overrides)
    return db.issue(**kwargs)  # type: ignore[arg-type]


def _token(issued: IssuedLicence, private_key: object, kid: str) -> bytes:
    """The file the customer would receive, built from the ledger's record."""
    payload = LicensePayloadV1(
        schema_version=1,
        license_id=issued.licence_id,
        customer=issued.pharmacy_id,
        hwid=issued.hardware_id,
        issued_at=issued.issued_at,
        valid_until=issued.expires_at,
        kind="subscription",
        features=[],
    )
    return sign_payload(payload, private_key=private_key, kid=kid)


def test_issued_token_verifies_in_a_build_trusting_the_current_and_next_kid(
    ledger: LedgerDB,
) -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    signing_key = Ed25519PrivateKey.generate()
    next_key = Ed25519PrivateKey.generate()
    issued = _issue(ledger)
    ring = LicenseKeyRing({KID_N: signing_key.public_key(), KID_NEXT: next_key.public_key()})

    container = parse_license_file(_token(issued, signing_key, KID_N), keys=ring)

    assert container.payload.license_id == issued.licence_id
    assert container.payload.hwid == HWID_OLD
    assert ledger.check(issued.licence_id)["status"] == "active"


def test_token_signed_by_an_unknown_kid_is_refused(ledger: LedgerDB) -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    signing_key = Ed25519PrivateKey.generate()
    next_key = Ed25519PrivateKey.generate()
    issued = _issue(ledger)
    ring = LicenseKeyRing({KID_NEXT: next_key.public_key()})  # N has been retired

    with pytest.raises(api_payload.LicensingError) as excinfo:
        parse_license_file(_token(issued, signing_key, KID_N), keys=ring)

    assert excinfo.value.reason == "unknown_kid"
    # and the ledger is what tells the owner this retirement was wrong
    assert ledger.retire_check(KID_N) == {"kid": KID_N, "live_licences": 1, "may_retire": False}


def test_a_revoked_licence_stops_at_the_next_check(ledger: LedgerDB) -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    signing_key = Ed25519PrivateKey.generate()
    issued = _issue(ledger)
    ring = LicenseKeyRing({KID_N: signing_key.public_key()})
    token = _token(issued, signing_key, KID_N)

    # Before: the file opens and the ledger says active.
    assert parse_license_file(token, keys=ring).payload.license_id == issued.licence_id
    assert ledger.check(issued.licence_id)["status"] == "active"

    ledger.revoke(
        licence_id=issued.licence_id, actor="owner", reason="refund", note="customer returned it"
    )

    # After: the file is still genuine — revocation is not a forged signature —
    # but the answer the device caches now refuses it.
    assert parse_license_file(token, keys=ring).payload.license_id == issued.licence_id
    state = ledger.check(issued.licence_id)
    assert state["status"] == "revoked"
    assert state["revoked_reason"] == "refund"
    assert ledger.live_for_kid(KID_N) == 0
    assert ledger.retire_check(KID_N)["may_retire"] is True


def test_reissue_for_a_new_hardware_id_leaves_the_old_superseded_not_deleted(
    ledger: LedgerDB,
) -> None:
    old = _issue(ledger)

    new = ledger.reissue(
        licence_id=old.licence_id,
        new_hardware_id=HWID_NEW,
        actor="owner",
        reason="device replaced after a failure",
        now=NOW + timedelta(days=30),
    )

    old_state = ledger.check(old.licence_id)
    new_state = ledger.check(new.licence_id)

    # the old row still exists, still carries its own hardware id, and reads superseded
    assert old_state["licence_id"] == old.licence_id
    assert old_state["hardware_id"] == HWID_OLD
    assert old_state["status"] == "superseded"
    assert old_state["superseded_by"] == new.licence_id
    # the new one is live on the new hardware, same pharmacy
    assert new_state["status"] == "active"
    assert new_state["hardware_id"] == HWID_NEW
    assert new_state["pharmacy_id"] == old.pharmacy_id
    # the chain of events is readable: issued, then re-issued pointing backwards
    events = ledger.events(new.licence_id)
    assert [e["event_type"] for e in events] == ["issued", "re-issued"]
    assert events[1]["related_license_id"] == old.licence_id
    assert events[1]["reason"] == "device replaced after a failure"
    # the pharmacy has exactly one live licence
    assert ledger.paying_customers(now=NOW + timedelta(days=31)) == 1


def test_the_ledger_refuses_updates_and_deletes(ledger: LedgerDB) -> None:
    import psycopg2

    issued = _issue(ledger)
    conn = psycopg2.connect(DSN)
    try:
        with conn.cursor() as cur:
            with pytest.raises(psycopg2.errors.RestrictViolation):
                cur.execute(
                    "UPDATE license_ledger.licences SET hardware_id = %s WHERE licence_id = %s",
                    (HWID_NEW, issued.licence_id),
                )
        conn.rollback()
        with conn.cursor() as cur:
            with pytest.raises(psycopg2.errors.RestrictViolation):
                cur.execute(
                    "DELETE FROM license_ledger.license_events WHERE licence_id = %s",
                    (issued.licence_id,),
                )
        conn.rollback()
    finally:
        conn.close()


def test_a_second_live_licence_for_one_pharmacy_is_refused(ledger: LedgerDB) -> None:
    _issue(ledger)
    with pytest.raises(LedgerError) as excinfo:
        _issue(ledger, hardware_id=HWID_NEW)
    assert excinfo.value.code == "already_licensed"


def test_a_revoked_licence_is_not_reissued(ledger: LedgerDB) -> None:
    issued = _issue(ledger)
    ledger.revoke(licence_id=issued.licence_id, actor="owner", reason="fraud")
    with pytest.raises(LedgerError) as excinfo:
        ledger.reissue(
            licence_id=issued.licence_id,
            new_hardware_id=HWID_NEW,
            actor="owner",
            reason="replacement",
            now=NOW + timedelta(days=1),
        )
    assert excinfo.value.code == "licence_revoked"


def test_paying_customers_counts_distinct_pharmacies(ledger: LedgerDB) -> None:
    _issue(ledger, pharmacy_id="ph-a")
    _issue(ledger, pharmacy_id="ph-b")
    third = _issue(ledger, pharmacy_id="ph-c")
    ledger.revoke(licence_id=third.licence_id, actor="owner", reason="chargeback")
    assert ledger.paying_customers(now=NOW + timedelta(days=1)) == 2


def test_activation_is_recorded_with_the_hardware_it_happened_on(ledger: LedgerDB) -> None:
    issued = _issue(ledger)
    ledger.activate(
        licence_id=issued.licence_id,
        hardware_id=HWID_OLD,
        actor="device",
        client_version="1.1.0",
        now=NOW + timedelta(hours=2),
    )
    state = ledger.check(issued.licence_id)
    assert state["activated_at"] is not None
    assert state["activated_hardware_id"] == HWID_OLD
    with pytest.raises(LedgerError) as excinfo:
        ledger.activate(
            licence_id=issued.licence_id,
            hardware_id=HWID_NEW,
            actor="device",
            now=NOW + timedelta(hours=3),
        )
    assert excinfo.value.code == "hardware_mismatch"
