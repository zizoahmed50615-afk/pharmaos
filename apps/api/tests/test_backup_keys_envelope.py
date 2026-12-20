"""The keys envelope: a stolen archive cannot yield the field-encryption key.

The archive still holds db.dump under the backup key, but the key bundle is
wrapped under a recovery key that is never written into the file. These tests
hold the three properties that make that real rather than decorative: the bundle
round-trips with the right key, refuses with the wrong one while naming what is
missing, and binds the header so an edited archive id cannot be used to make a
restore try the wrong key quietly.
"""

import os

import pytest

from pharmaos_api.services import backup_service
from pharmaos_api.services.backup_service import BackupError

KEYS_JSON = b'{"jwt_private_key":"PRIVATE-MATERIAL","field_encryption_key":"FIELD-MATERIAL"}'


def _recovery_key() -> bytes:
    return os.urandom(32)


def test_the_bundle_round_trips_with_its_recovery_key() -> None:
    recovery = _recovery_key()
    archive_id = backup_service.new_archive_id()

    blob = backup_service.wrap_keys_for_archive(KEYS_JSON, recovery, archive_id)

    assert backup_service.keys_envelope_archive_id(blob) == archive_id
    assert backup_service.unwrap_keys_from_archive(blob, recovery) == KEYS_JSON


def test_no_key_material_appears_in_the_envelope() -> None:
    recovery = _recovery_key()
    blob = backup_service.wrap_keys_for_archive(
        KEYS_JSON, recovery, backup_service.new_archive_id()
    )

    assert b"PRIVATE-MATERIAL" not in blob
    assert b"FIELD-MATERIAL" not in blob
    # and the recovery key itself is nowhere in the file
    assert recovery not in blob


def test_the_wrong_recovery_key_fails_closed_and_says_which_key() -> None:
    archive_id = backup_service.new_archive_id()
    blob = backup_service.wrap_keys_for_archive(KEYS_JSON, _recovery_key(), archive_id)

    with pytest.raises(BackupError) as excinfo:
        backup_service.unwrap_keys_from_archive(blob, _recovery_key())

    message = str(excinfo.value)
    assert archive_id in message
    assert "recovery key" in message


def test_a_missing_recovery_key_names_the_archive_and_the_missing_key() -> None:
    archive_id = backup_service.new_archive_id()
    blob = backup_service.wrap_keys_for_archive(KEYS_JSON, _recovery_key(), archive_id)

    with pytest.raises(BackupError) as excinfo:
        backup_service.unwrap_keys_from_archive(blob, b"")

    assert archive_id in str(excinfo.value)
    assert "needs its recovery key" in str(excinfo.value)


def test_an_edited_archive_id_is_refused_rather_than_deriving_a_wrong_key() -> None:
    recovery = _recovery_key()
    archive_id = backup_service.new_archive_id()
    blob = bytearray(backup_service.wrap_keys_for_archive(KEYS_JSON, recovery, archive_id))

    # same length, different id: the header is authenticated, so this must fail
    header_len = len(backup_service.KEYS_ENVELOPE_MAGIC) + 1
    blob[header_len] = ord("f") if blob[header_len] != ord("f") else ord("e")

    with pytest.raises(BackupError):
        backup_service.unwrap_keys_from_archive(bytes(blob), recovery)


def test_two_archives_of_the_same_bundle_differ() -> None:
    recovery = _recovery_key()
    first = backup_service.wrap_keys_for_archive(
        KEYS_JSON, recovery, backup_service.new_archive_id()
    )
    second = backup_service.wrap_keys_for_archive(
        KEYS_JSON, recovery, backup_service.new_archive_id()
    )

    assert first != second
    assert backup_service.unwrap_keys_from_archive(first, recovery) == KEYS_JSON
    assert backup_service.unwrap_keys_from_archive(second, recovery) == KEYS_JSON


def test_an_archive_without_its_recovery_key_fails_closed_and_names_it(monkeypatch) -> None:
    """The property that matters on a fresh device: refuse, and say which key."""

    archive_id = backup_service.new_archive_id()
    envelope = backup_service.wrap_keys_for_archive(KEYS_JSON, _recovery_key(), archive_id)
    monkeypatch.setattr(backup_service.keystore, "get_recovery_key", lambda: None)

    with pytest.raises(BackupError) as excinfo:
        backup_service.keys_from_archive_members({backup_service.KEYS_ENVELOPE_FILENAME: envelope})

    assert archive_id in str(excinfo.value)
    assert "recovery key" in str(excinfo.value)


def test_a_legacy_archive_still_opens_and_is_marked_legacy() -> None:
    keys, legacy = backup_service.keys_from_archive_members(
        {backup_service.LEGACY_KEYS_FILENAME: KEYS_JSON}
    )

    assert legacy is True
    assert keys["jwt_private_key"] == "PRIVATE-MATERIAL"


def test_an_enveloped_archive_is_not_marked_legacy(monkeypatch) -> None:
    recovery = _recovery_key()
    envelope = backup_service.wrap_keys_for_archive(
        KEYS_JSON, recovery, backup_service.new_archive_id()
    )
    monkeypatch.setattr(backup_service.keystore, "get_recovery_key", lambda: recovery)

    keys, legacy = backup_service.keys_from_archive_members(
        {backup_service.KEYS_ENVELOPE_FILENAME: envelope}
    )

    assert legacy is False
    assert keys["field_encryption_key"] == "FIELD-MATERIAL"


def test_an_archive_with_no_key_bundle_is_refused() -> None:
    with pytest.raises(BackupError):
        backup_service.keys_from_archive_members({"db.dump": b"x"})


def test_the_recovery_key_is_a_second_secret_and_survives_a_reimport() -> None:
    """The kit round-trip at the keystore level: generate, print, re-import.

    A restore path must never generate one - get_recovery_key is the
    non-generating read, and a device with no kit gets None so the failure is
    loud rather than a key that can never open the archive.
    """

    from pharmaos_api.security import keystore

    generated = keystore.ensure_recovery_key()
    assert len(generated) == 32
    assert keystore.get_recovery_key() == generated
    # the backup key is a different secret, not the same bytes under two names
    assert keystore.get_recovery_key() != keystore.ensure_backup_key()

    replacement = os.urandom(32)
    keystore.set_recovery_key(replacement)
    assert keystore.get_recovery_key() == replacement

    keystore.mark_recovery_kit_confirmed()
    assert keystore.recovery_kit_confirmed() is True


def test_the_clock_key_can_only_be_imported_with_the_recovery_key(monkeypatch) -> None:
    """`backup import-keys` is the surgical heal path, and it needs the kit too.

    It reads the bundle through the same reader as a full restore, so a device
    holding only the backup key cannot pull the clock HMAC key out of an
    enveloped archive - the failure is the same one, naming the archive.
    """

    recovery = _recovery_key()
    archive_id = backup_service.new_archive_id()
    envelope = backup_service.wrap_keys_for_archive(KEYS_JSON, recovery, archive_id)

    monkeypatch.setattr(backup_service.keystore, "get_recovery_key", lambda: None)
    with pytest.raises(BackupError) as excinfo:
        backup_service.parse_keys_bundle(
            {backup_service.KEYS_ENVELOPE_FILENAME: envelope}, require_db_password=False
        )
    assert archive_id in str(excinfo.value)

    monkeypatch.setattr(backup_service.keystore, "get_recovery_key", lambda: recovery)
    keys = backup_service.parse_keys_bundle(
        {backup_service.KEYS_ENVELOPE_FILENAME: envelope}, require_db_password=False
    )
    assert keys["jwt_private_key"] == "PRIVATE-MATERIAL"
