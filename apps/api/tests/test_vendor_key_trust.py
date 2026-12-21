"""THE STARTUP ASSERTION, proven where its dependencies exist.

check:rehearsal-key proves the SHAPE of the production trust set in CI without the API's dependencies: one
entry at most, no import path from the app to licensing/dev_keys.py. It cannot prove the assertion refuses,
because importing the app needs pydantic. That proof lives here, and it is the one that matters: a build with
two keys must fail to start, and a build with a key we hold must fail to start, not warn.

Run: cd apps/api && python -m pytest tests/test_vendor_key_trust.py -q
"""

from __future__ import annotations

import sys

import pytest

import sys
from pathlib import Path

from pharmaos_api.licensing import vendor_key

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "devtools"))
from dev_keys import DEV_LICENSE_PUBLIC_KEYS, REHEARSAL_LICENSE_PUBLIC_KEY  # noqa: E402

ONE_VENDOR_KEY = {"0badf00d": "-----BEGIN PUBLIC KEY-----\nvendor\n-----END PUBLIC KEY-----\n"}


@pytest.fixture
def production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHARMAOS_ENV", "production")
    monkeypatch.delenv("PHARMAOS_ALLOW_DEV_TRUST", raising=False)


def test_source_tree_is_empty_and_therefore_refuses_to_verify() -> None:
    # THE PRE-LAUNCH STATE. No vendor key has been generated, so the shipped map is empty. That is not a
    # bug to paper over with a dev key: an empty ring fails closed and no licence parses.
    assert vendor_key.VENDOR_LICENSE_PUBLIC_KEYS == {}
    with pytest.raises(Exception):
        vendor_key.vendor_key_ring()


def test_production_refuses_two_keys(production: None) -> None:
    with pytest.raises(RuntimeError, match="refusing to start"):
        vendor_key.assert_single_trusted_key_in_production(
            {**ONE_VENDOR_KEY, "0badf00e": ONE_VENDOR_KEY["0badf00d"]}
        )


def test_production_refuses_no_key(production: None) -> None:
    with pytest.raises(RuntimeError, match="refusing to start"):
        vendor_key.assert_single_trusted_key_in_production({})


@pytest.mark.parametrize("dev_keys", [DEV_LICENSE_PUBLIC_KEYS, REHEARSAL_LICENSE_PUBLIC_KEY])
def test_production_refuses_a_key_we_hold(
    production: None, dev_keys: dict[str, str | None]
) -> None:
    # THE REFUSAL IS THE CONTRACT; THE CLAUSE DEPENDS ON THE SET. A one-entry set of ours refuses on the
    # identity clause ("not the vendor kid"), and a set of two refuses on the count clause ("carries 2
    # key(s)") before identity is even asked. DEV_LICENSE_PUBLIC_KEYS gained a second key on 19 Dec, so
    # this test pinned the identity wording and went red on a tree where the behaviour was right. It
    # asserts the sentence every refusal shares; the identity clause has its own single-key test below.
    with pytest.raises(RuntimeError, match="refusing to start"):
        vendor_key.assert_single_trusted_key_in_production(dict(dev_keys))


def test_production_refuses_one_key_that_is_not_the_vendor_kid(production: None) -> None:
    """THE SHARPEST CASE, and the one this tree was actually in: one entry, and it is not his.

    A count of entries would pass a single-entry ring holding a development key. The assertion names the kid.
    """
    with pytest.raises(RuntimeError, match="not the vendor kid"):
        vendor_key.assert_single_trusted_key_in_production(dict(ONE_VENDOR_KEY))


def test_production_starts_once_the_vendor_kid_is_baked(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The day the business bakes its key: one entry, named, and the process starts.
    monkeypatch.setattr(vendor_key, "VENDOR_KID", "0badf00d")
    vendor_key.assert_single_trusted_key_in_production(dict(ONE_VENDOR_KEY))


def test_the_verification_path_refuses_a_dev_key_in_production(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """THE RING IS THE SECOND WALL. Every verify path goes through vendor_key_ring(), so a production process
    cannot verify against a trust set holding a key we hold even if something else forgot to ask."""
    monkeypatch.setattr(vendor_key, "VENDOR_LICENSE_PUBLIC_KEYS", dict(DEV_LICENSE_PUBLIC_KEYS))
    with pytest.raises(RuntimeError, match="refusing to start"):
        vendor_key.vendor_key_ring()


def test_the_dev_only_module_refuses_in_production(production: None) -> None:
    """The keys we hold live outside the package now, so this is the only way they can enter a process - and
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
    vendor_key.assert_single_trusted_key_in_production(
        {**ONE_VENDOR_KEY, **DEV_LICENSE_PUBLIC_KEYS}
    )


def test_the_planted_two_key_build_fails_to_start(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """THE PLANT: a two-key trust set in the module the process reads, and the no-argument call refuses.

    This is the call create_app() makes first, with no argument, so it is the wall's actual path rather than
    a hand-fed set. The plant is what makes the assertion a guard instead of a description: put a second key
    where the process looks and the process must not start.
    """
    monkeypatch.setattr(
        vendor_key,
        "VENDOR_LICENSE_PUBLIC_KEYS",
        {**ONE_VENDOR_KEY, "0badf00e": ONE_VENDOR_KEY["0badf00d"]},
    )
    with pytest.raises(RuntimeError, match="refusing to start"):
        vendor_key.assert_single_trusted_key_in_production()


def test_the_planted_two_key_ring_stops_the_app_from_serving(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """THE WALL WHERE IT BELONGS: the app is refused at STARTUP, not at import.

    create_app() no longer asserts - main.py ends with `app = create_app()` at module level, so an assertion
    there refuses to IMPORT as well as to serve, and that blocks the installer's migration step and OpenAPI
    generation in a tree with no vendor key. Serving is where the risk is, so the plant enters the lifespan.
    """
    from fastapi.testclient import TestClient

    monkeypatch.setattr(
        vendor_key,
        "VENDOR_LICENSE_PUBLIC_KEYS",
        {**ONE_VENDOR_KEY, "0badf00e": ONE_VENDOR_KEY["0badf00d"]},
    )
    from pharmaos_api.main import create_app

    with pytest.raises(RuntimeError, match="refusing to start"):
        with TestClient(create_app()):
            pass


def test_importing_the_app_in_a_production_tree_with_no_vendor_key_still_works(
    production: None,
) -> None:
    """THE DELIBERATE ASYMMETRY. No vendor key: importing must work, serving must not.

    A tool that imports the app - the installer's migration runner, an OpenAPI dump, this suite - must not be
    blocked by a licensing wall that exists to stop a process from serving. The refusal is in the lifespan and
    in vendor_key_ring(); import is left alone on purpose.
    """
    import importlib

    module = importlib.import_module("pharmaos_api.main")
    assert callable(module.create_app)
    # ...and the verification path still refuses, so nothing verifies around the wall.
    with pytest.raises(RuntimeError, match="refusing to start"):
        vendor_key.vendor_key_ring()
