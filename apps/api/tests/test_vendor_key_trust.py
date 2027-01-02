"""THE STARTUP ASSERTION, proven where its dependencies exist.

check:rehearsal-key proves the SHAPE of the production trust set in CI without the API's
dependencies: the
vendor kid present, no kid we hold, and no import path from the app to licensing/dev_keys.py. It
cannot prove
the assertion refuses, because importing the app needs pydantic. That proof lives here, and it is
the one that
matters: a build carrying a key we hold must fail to start, a build with no vendor kid must fail to
start, and
a licence signed by a key the build does not carry must be refused rather than checked against
another key.

Run: cd apps/api && python -m pytest tests/test_vendor_key_trust.py -q
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization

from pharmaos_api.licensing import vendor_key
from pharmaos_api.licensing.errors import LicensingError
from pharmaos_api.licensing.payload import parse_license_file
from pharmaos_api.licensing.trust_policy import HELD_KIDS

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "devtools"))
from dev_keys import DEV_KIDS, DEV_LICENSE_PUBLIC_KEYS, REHEARSAL_LICENSE_PUBLIC_KEY  # noqa: E402

from tests.licensing.helpers import TEST_KID, make_license, make_vendor_key  # noqa: E402

# A kid nobody holds: the second vendor key a rotation would bake next to the current one.
ROTATION_KID = "0badf00e"
# A kid the build does not carry at all, and a keypair it has never seen.
FOREIGN_KID = "thirdkid"


def _pem(key: object) -> str:
    return key.public_bytes(  # type: ignore[attr-defined]
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode("ascii")


@pytest.fixture
def production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHARMAOS_ENV", "production")
    monkeypatch.delenv("PHARMAOS_ALLOW_DEV_TRUST", raising=False)


def test_the_source_tree_carries_the_vendor_key_and_no_key_we_hold() -> None:
    # THE BAKED STATE. Until 23 Dec 2026 this asserted the map was EMPTY, because the vendor keypair
    # did not
    # exist and an empty set failing closed was the honest answer. The keypair exists: the map
    # carries the kid
    # the build names, and it carries nothing whose private half is in this sandbox.
    assert vendor_key.VENDOR_KID
    assert vendor_key.VENDOR_KID in vendor_key.VENDOR_LICENSE_PUBLIC_KEYS
    assert not set(vendor_key.VENDOR_LICENSE_PUBLIC_KEYS) & HELD_KIDS


def test_the_runtime_and_the_dev_module_name_the_same_keys_we_hold() -> None:
    """THE SET EXISTS TWICE AND MUST NOT DRIFT. trust_policy.py carries it so a gate with no API
    dependencies
    can run the rule; dev_keys.py carries it because that module has to live outside the package. A
    key added
    to one and not the other is a key the wall cannot see, so the two are asserted equal here."""
    assert HELD_KIDS == DEV_KIDS


def test_production_starts_on_the_baked_trust_set(production: None) -> None:
    # The day the business bakes its key: the named kid, nothing of ours, and the process starts.
    vendor_key.assert_vendor_trust_set_in_production()
    ring = vendor_key.vendor_key_ring()
    assert vendor_key.VENDOR_KID in ring


def test_production_refuses_no_key(production: None) -> None:
    with pytest.raises(RuntimeError, match="refusing to start"):
        vendor_key.assert_vendor_trust_set_in_production({})


def test_production_refuses_a_set_without_the_vendor_kid(production: None) -> None:
    """THE SHARPEST CASE, and the one this tree was actually in: one entry, and it is not his.

    A count of entries would pass a single-entry ring holding a development key. The assertion names
    the kid.
    """
    vendor = make_vendor_key()
    with pytest.raises(RuntimeError, match="not the vendor kid"):
        vendor_key.assert_vendor_trust_set_in_production({ROTATION_KID: _pem(vendor.public_key())})


def test_production_refuses_a_vendor_kid_alongside_a_key_we_hold(production: None) -> None:
    """THE CLAUSE THAT REPLACED THE COUNT, and the hole it closes.

    A build may carry more than one vendor kid, so "more than one entry" is no longer a refusal.
    What must
    still refuse is a set that carries ours: the vendor kid present is not enough if a key whose
    private half
    is in this sandbox is next to it, because then we can sign a licence that build will accept.
    """
    vendor = make_vendor_key()
    ours = make_vendor_key()
    with pytest.raises(RuntimeError, match="a key we hold"):
        vendor_key.assert_vendor_trust_set_in_production(
            {vendor_key.VENDOR_KID: _pem(vendor.public_key()), "2b5c2c97": _pem(ours.public_key())}
        )


@pytest.mark.parametrize("dev_keys", [DEV_LICENSE_PUBLIC_KEYS, REHEARSAL_LICENSE_PUBLIC_KEY])
def test_production_refuses_the_keys_we_hold(
    production: None, dev_keys: dict[str, str | None]
) -> None:
    # THE REFUSAL IS THE CONTRACT; THE CLAUSE DEPENDS ON THE SET. A set of ours with no vendor kid
    # refuses on
    # the identity clause ("not the vendor kid"); one that also carries the vendor kid refuses on
    # the held
    # clause. This asserts the sentence every refusal shares, and the two clauses have their own
    # tests above.
    with pytest.raises(RuntimeError, match="refusing to start"):
        vendor_key.assert_vendor_trust_set_in_production(dict(dev_keys))


def test_production_accepts_a_second_vendor_kid_for_rotation(production: None) -> None:
    """ROOM TO ROTATE, on purpose. A licence carries the kid that signed it, so a build that trusts
    the old
    and the new vendor kid opens both files - that is what a rotation is, and it must not need a
    code change
    to the wall."""
    vendor = make_vendor_key()
    next_vendor = make_vendor_key()
    vendor_key.assert_vendor_trust_set_in_production(
        {
            vendor_key.VENDOR_KID: _pem(vendor.public_key()),
            ROTATION_KID: _pem(next_vendor.public_key()),
        }
    )


def test_the_verification_path_refuses_a_dev_key_in_production(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """THE RING IS THE SECOND WALL. Every verify path goes through vendor_key_ring(), so a
    production process
    cannot verify against a trust set holding a key we hold even if something else forgot to ask."""
    monkeypatch.setattr(vendor_key, "VENDOR_LICENSE_PUBLIC_KEYS", dict(DEV_LICENSE_PUBLIC_KEYS))
    with pytest.raises(RuntimeError, match="refusing to start"):
        vendor_key.vendor_key_ring()


def test_a_licence_signed_by_the_trusted_key_verifies_on_a_build_that_has_only_the_public_half(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BOTH DIRECTIONS, on one build, through the real verification entry point.

    The process carries a public half and nothing else, exactly as a packaged build does. A licence
    signed by
    that key parses; a licence signed by a key the build has never seen is refused as unknown_kid
    rather than
    quietly checked against the key it does have; and a licence claiming the trusted kid with
    somebody else's
    signature is refused as a bad signature. That is the whole trust direction of a sold licence.
    """
    trusted = make_vendor_key()
    stranger = make_vendor_key()
    monkeypatch.setattr(
        vendor_key, "VENDOR_LICENSE_PUBLIC_KEYS", {TEST_KID: _pem(trusted.public_key())}
    )
    monkeypatch.setattr(vendor_key, "VENDOR_KID", TEST_KID)
    ring = vendor_key.vendor_key_ring()

    container = parse_license_file(make_license(trusted, license_id="LIC-2026-000001"), keys=ring)
    assert container.kid == TEST_KID
    assert container.payload.license_id == "LIC-2026-000001"

    with pytest.raises(LicensingError) as unknown:
        parse_license_file(
            make_license(stranger, license_id="LIC-2026-000002", kid=FOREIGN_KID), keys=ring
        )
    assert unknown.value.reason == "unknown_kid"

    with pytest.raises(LicensingError) as forged:
        parse_license_file(make_license(stranger, license_id="LIC-2026-000003"), keys=ring)
    assert forged.value.reason == "bad_signature"


def test_the_dev_only_module_refuses_in_production(production: None) -> None:
    """The keys we hold live outside the package now, so this is the only way they can enter a
    process - and
    it refuses in production before it looks at anything."""
    from dev_keys import trust_rehearsal_key

    with pytest.raises(RuntimeError, match="production process"):
        trust_rehearsal_key({})


def test_the_dev_only_module_needs_the_flag_in_development(monkeypatch: pytest.MonkeyPatch) -> None:
    from dev_keys import trust_rehearsal_key

    monkeypatch.setenv("PHARMAOS_ENV", "development")
    monkeypatch.delenv("PHARMAOS_LICENSE_ALLOW_REHEARSAL_KEY", raising=False)
    with pytest.raises(RuntimeError, match="PHARMAOS_LICENSE_ALLOW_REHEARSAL_KEY"):
        trust_rehearsal_key({})
    monkeypatch.setenv("PHARMAOS_LICENSE_ALLOW_REHEARSAL_KEY", "1")
    merged = trust_rehearsal_key({})
    assert set(DEV_LICENSE_PUBLIC_KEYS) <= set(merged)


def test_development_does_not_run_the_assertion(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHARMAOS_ENV", "development")
    # A development process keeps both keys on purpose; the wall is a production wall.
    vendor_key.assert_vendor_trust_set_in_production(
        {
            **{
                vendor_key.VENDOR_KID: "-----BEGIN PUBLIC KEY-----\nvendor\n-----END PUBLIC KEY-----\n"  # noqa: E501 - string or docstring content that must stay character-for-character; wrapping it would change the value
            },
            **DEV_LICENSE_PUBLIC_KEYS,
        }
    )


def test_the_planted_trust_set_in_the_module_refuses_to_serve(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """THE PLANT: a key we hold next to the vendor kid, in the dict the process reads, and the
    no-argument
    call refuses.

    This is the call create_app() makes first, with no argument, so it is the wall's actual path
    rather than a
    hand-fed set. The plant is what makes the assertion a guard instead of a description: put a key
    we can
    sign with where the process looks and the process must not start.
    """
    ours = make_vendor_key()
    monkeypatch.setattr(
        vendor_key,
        "VENDOR_LICENSE_PUBLIC_KEYS",
        {vendor_key.VENDOR_KID: _pem(ours.public_key()), "2b5c2c97": _pem(ours.public_key())},
    )
    with pytest.raises(RuntimeError, match="refusing to start"):
        vendor_key.assert_vendor_trust_set_in_production()


def test_the_planted_trust_set_stops_the_app_from_serving(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """THE WALL WHERE IT BELONGS: the app is refused at STARTUP, not at import.

    create_app() no longer asserts - main.py ends with `app = create_app()` at module level, so an
    assertion
    there refuses to IMPORT as well as to serve, and that blocks the installer's migration step and
    OpenAPI
    generation. Serving is where the risk is, so the plant enters the lifespan.
    """
    from fastapi.testclient import TestClient

    ours = make_vendor_key()
    monkeypatch.setattr(
        vendor_key,
        "VENDOR_LICENSE_PUBLIC_KEYS",
        {vendor_key.VENDOR_KID: _pem(ours.public_key()), "2b5c2c97": _pem(ours.public_key())},
    )
    from pharmaos_api.main import create_app

    with pytest.raises(RuntimeError, match="refusing to start"), TestClient(create_app()):
        pass


def test_importing_the_app_in_a_production_tree_works(production: None) -> None:
    """THE DELIBERATE ASYMMETRY. Import must work; serving is where the wall stands.

    A tool that imports the app - the installer's migration runner, an OpenAPI dump, this suite -
    must not be
    blocked by a licensing wall that exists to stop a process from serving. With the vendor key
    baked, the
    verification path opens as well, and that is the state the installer rehearsal needs.
    """
    import importlib

    module = importlib.import_module("pharmaos_api.main")
    assert callable(module.create_app)
    assert vendor_key.VENDOR_KID in vendor_key.vendor_key_ring()
