"""The wall, proved where a harness would otherwise patch it away.

The vendor trust set is a module dict that reads nothing else, and `vendor_key_ring()` is the one
entry point every verification path uses. A test that patches `vendor_key_ring` itself - as the
activation route test does - never calls the assertion, so it proves nothing about a production
process. These two tests plant a generated key in the dict and call the real function, once in each
mode: production refuses, a test process gets a ring. The key is generated in memory per test;
nothing is written to the repo or to disk.
"""

from __future__ import annotations

import pytest
from cryptography.hazmat.primitives import serialization

from pharmaos_api.licensing import vendor_key
from tests.licensing.helpers import TEST_KID, make_vendor_key


def _pem(key: object) -> str:
    return key.public_bytes(  # type: ignore[attr-defined]
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode("ascii")


def test_production_ring_refuses_a_test_key_planted_in_the_module(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A key we can sign against, in the dict the process reads, in a production process: refuse to verify."""  # noqa: E501 - string or docstring content that must stay character-for-character; wrapping it would change the value
    vendor = make_vendor_key()
    monkeypatch.setattr(
        vendor_key, "VENDOR_LICENSE_PUBLIC_KEYS", {TEST_KID: _pem(vendor.public_key())}
    )
    monkeypatch.setenv("PHARMAOS_ENV", "production")
    with pytest.raises(RuntimeError, match="refusing to start"):
        vendor_key.vendor_key_ring()


def test_the_same_plant_in_a_test_process_returns_a_ring(monkeypatch: pytest.MonkeyPatch) -> None:
    """The refusal is the production wall, not a broken ring: the same set resolves outside production."""  # noqa: E501 - string or docstring content that must stay character-for-character; wrapping it would change the value
    vendor = make_vendor_key()
    monkeypatch.setattr(
        vendor_key, "VENDOR_LICENSE_PUBLIC_KEYS", {TEST_KID: _pem(vendor.public_key())}
    )
    monkeypatch.setenv("PHARMAOS_ENV", "test")
    assert vendor_key.vendor_key_ring().resolve(TEST_KID) is not None
