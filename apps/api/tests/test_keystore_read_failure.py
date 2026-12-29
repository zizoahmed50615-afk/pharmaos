"""A failed keyring READ in production is an error, never 'secret missing'."""

import pytest
from keyring.errors import KeyringError

from pharmaos_api.security import keystore


class _ProdSettings:
    is_production = True


def _boom(name: str) -> str | None:
    raise KeyringError("backend locked")


def test_production_read_failure_raises_not_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(keystore, "_keyring_read", _boom)
    monkeypatch.setattr(keystore, "get_settings", lambda: _ProdSettings())
    with pytest.raises(keystore.KeystoreUnavailableError):
        keystore.get_secret("ENCRYPTION_KEY")
    with pytest.raises(keystore.KeystoreUnavailableError):
        keystore.get_clock_hmac_key()


def test_production_absent_secret_is_still_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(keystore, "_keyring_read", lambda name: None)
    monkeypatch.setattr(keystore, "get_settings", lambda: _ProdSettings())
    assert keystore.get_secret("ENCRYPTION_KEY") is None


# ---------------------------------------------------------------------------
# A FROZEN BUILD IS NOT A DEV SHELL (2026-12-26).
#
# Measured with a keyring backend that raises: the bundled exe run with PHARMAOS_ENV=development
# wrote
# PROBE_SECRET to a plaintext 0600 dev store and read it back, while production and unset both
# raised.
# The dev store holds the DB password, the JWT key and the backup key, and the same variable also
# moved
# the data dir to the CWD. So the refusal is on sys.frozen, which the environment cannot set, and a
# source checkout keeps development because that is where local work happens.
# ---------------------------------------------------------------------------

import sys  # noqa: E402

from pharmaos_api import config  # noqa: E402


def _frozen(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)


def test_a_frozen_build_refuses_development_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    _frozen(monkeypatch)
    monkeypatch.setenv("PHARMAOS_ENV", "development")
    with pytest.raises(config.ConfigError) as raised:
        config.process_env_name()
    message = str(raised.value)
    assert "development" in message, message
    assert "frozen" in message, message
    assert "plaintext" in message, "the refusal does not say what it is preventing"


def test_a_frozen_build_refuses_every_mode_but_production(monkeypatch: pytest.MonkeyPatch) -> None:
    # Not just development: every non-production mode reaches the same dev store, so the guard is on
    # the mode set, not on one word.
    _frozen(monkeypatch)
    for mode in ("development", "test", "staging", "prod"):
        monkeypatch.setenv("PHARMAOS_ENV", mode)
        with pytest.raises(config.ConfigError):
            config.process_env_name()


def test_a_frozen_build_runs_production(monkeypatch: pytest.MonkeyPatch) -> None:
    _frozen(monkeypatch)
    monkeypatch.delenv("PHARMAOS_ENV", raising=False)
    assert config.process_env_name() == "production"
    monkeypatch.setenv("PHARMAOS_ENV", "production")
    assert config.process_env_name() == "production"


def test_a_source_checkout_still_allows_development(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.setenv("PHARMAOS_ENV", "development")
    assert config.process_env_name() == "development"


def test_a_frozen_build_never_writes_the_plaintext_dev_store(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The guard has to sit in front of the WRITE, not only in front of the name: this drives the
    # real keystore path with a keyring that answers "no such secret" and asserts the dev store
    # is untouched.
    _frozen(monkeypatch)
    monkeypatch.setenv("PHARMAOS_ENV", "development")
    config.get_settings.cache_clear()
    written: list[str] = []
    monkeypatch.setattr(keystore, "_keyring_read", lambda name: None)
    monkeypatch.setattr(keystore, "_dev_set", lambda name, value: written.append(name))
    with pytest.raises(config.ConfigError):
        keystore.get_secret("ENCRYPTION_KEY")
    assert written == [], f"the dev store was written in a frozen build: {written}"
    config.get_settings.cache_clear()
