(
    """A licence signed by a kid this build does not trust is not a damaged file.

The defect these tests pin down: the pharmacy was told "The license file is invalid", re-sent"""
    """ the same
bytes, and got the same answer. The file was fine. The build was older than the key that signed"""
    """ it, and
nothing in the refusal said so - so the one action that would have worked (update) was the one"""
    """ the message
ruled out.

These tests are about WORDS, which is unusual here, and deliberate: the words are the whole fix. A
pharmacy that is told its file is broken does not install an update.
"""
)

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from pharmaos_api.errors import _FALLBACK_MESSAGES, ErrorCode
from pharmaos_api.licensing import key_schedule
from pharmaos_api.licensing.errors import LicensingError, licence_error_parts
from pharmaos_api.licensing.keyring import LicenseKeyRing
from pharmaos_api.licensing.payload import parse_license_file, verify_stored_payload
from tests.licensing.helpers import make_license

TRUSTED_KID = "aaaa1111"
FUTURE_KID = "9f3c7b21"


def _ring() -> LicenseKeyRing:
    return LicenseKeyRing({TRUSTED_KID: Ed25519PrivateKey.generate().public_key()})


def _future_file() -> bytes:
    return make_license(Ed25519PrivateKey.generate(), license_id="LIC-2026-000021", kid=FUTURE_KID)


def _refuse(raw: bytes) -> LicensingError:
    with pytest.raises(LicensingError) as excinfo:
        parse_license_file(raw, keys=_ring())
    return excinfo.value


def test_an_unknown_kid_says_the_file_is_fine_and_the_build_is_behind() -> None:
    error = _refuse(_future_file())
    assert error.code == ErrorCode.LICENSE_INVALID_SIGNATURE
    assert error.reason == "unknown_kid"
    message = str(error)
    assert "not damaged" in message
    assert "does not know yet" in message
    assert FUTURE_KID in message, "the key is the one fact support can act on"
    assert "update" in message, "the remedy has to be in the sentence, not inferred from it"
    assert "invalid" not in message.lower(), "the file is not the broken thing here"


def test_the_release_that_can_read_it_is_named_when_the_build_knows_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (
        """The schedule is baked at packaging; when the entry is there, the sentence names"""
        """ the version."""
    )
    monkeypatch.setitem(key_schedule.LICENCE_KEY_TRUSTED_FROM, FUTURE_KID, "1.3.0")
    message = str(_refuse(_future_file()))
    assert "PharmaOS 1.3.0 or later can read it" in message
    assert "invalid" not in message.lower()


def test_without_a_schedule_entry_the_sentence_names_the_version_that_is_running() -> None:
    (
        """The honest second form: no invented release number, the build's own version, and"""
        """ the update."""
    )
    message = str(_refuse(_future_file()))
    assert f"this version of PharmaOS ({key_schedule.build_version()})" in message
    assert "install the latest update" in message
    assert "or later can read it" not in message


def test_a_damaged_file_still_reads_as_invalid() -> None:
    (
        """The honest sentence must not spread to the case it is not about.

    A file whose signature does not verify IS a bad file, and a pharmacy that re-downloads it"""
        """ is doing the
    right thing. If this ever says "not damaged", the fix has become a lie in the other direction.
    """
    )
    good = make_license(Ed25519PrivateKey.generate(), license_id="LIC-2026-000022", kid=TRUSTED_KID)
    ring = LicenseKeyRing({TRUSTED_KID: Ed25519PrivateKey.generate().public_key()})
    with pytest.raises(LicensingError) as excinfo:
        parse_license_file(good, keys=ring)
    error = excinfo.value
    assert error.reason == "bad_signature"
    assert not str(error).startswith("This licence file is not damaged")
    _code, _status, message, details = licence_error_parts(error)
    assert message is None, "the code's own sentence is the right one for a damaged file"
    assert details == {"reason": "bad_signature"}
    assert "invalid" in _FALLBACK_MESSAGES[ErrorCode.LICENSE_INVALID_SIGNATURE].lower()


def test_the_envelope_carries_the_facts_the_screen_needs(monkeypatch: pytest.MonkeyPatch) -> None:
    """The screen must not parse an English sentence to find the kid or the version."""
    monkeypatch.setitem(key_schedule.LICENCE_KEY_TRUSTED_FROM, FUTURE_KID, "1.3.0")
    code, status, message, details = licence_error_parts(_refuse(_future_file()))
    assert code == ErrorCode.LICENSE_INVALID_SIGNATURE
    assert status == 400
    assert message is not None and "not damaged" in message
    assert details is not None
    assert details["reason"] == "unknown_kid"
    assert details["kid"] == FUTURE_KID
    assert details["readable_from_version"] == "1.3.0"
    assert details["build_version"] == key_schedule.build_version()


def test_a_stored_row_from_a_newer_key_says_the_same_thing() -> None:
    """Boot re-verification raises the same refusal, so it must not revert to the old words."""
    raw = _future_file()
    document = __import__("json").loads(raw)
    with pytest.raises(LicensingError) as excinfo:
        verify_stored_payload(
            document["payload"], document["signature"], kid=FUTURE_KID, keys=_ring()
        )
    assert excinfo.value.reason == "unknown_kid"
    assert "not damaged" in str(excinfo.value)
    assert "invalid" not in str(excinfo.value).lower()


def test_the_message_does_not_depend_on_a_clock_or_a_licence_date() -> None:
    (
        """Two files from the same unknown kid read the same, whatever they say about their"""
        """ own dates."""
    )
    first = str(_refuse(_future_file()))
    second = str(_refuse(_future_file()))
    assert first == second
    assert datetime.now(UTC).year >= 2026
