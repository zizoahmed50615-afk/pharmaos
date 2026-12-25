"""F-009: production refuses insecure cookies unless the API is loopback-only."""

import pytest

from pharmaos_api.config import ConfigError, Settings


def test_production_exposed_host_requires_secure_cookie() -> None:
    with pytest.raises(ConfigError):
        Settings(pharmaos_env="production", api_host="0.0.0.0", cookie_secure=False)  # noqa: S104
    with pytest.raises(ConfigError):
        Settings(pharmaos_env="production", api_host="192.168.1.20", cookie_secure=False)


def test_production_exposed_host_is_refused_even_with_a_secure_cookie() -> None:
    """
    THE COOKIE FLAG NO LONGER DECIDES THIS. A non-loopback API_HOST used to be allowed as long as
    COOKIE_SECURE was true, which made the guard a convention: the only thing between the API and
    the pharmacy's wifi was an operator setting a second variable correctly. A production API now
    refuses to bind off loopback at all; see test_api_host_must_be_loopback.py for the refusal and
    its sentence.
    """
    with pytest.raises(ConfigError, match="loopback"):
        Settings(pharmaos_env="production", api_host="0.0.0.0", cookie_secure=True)  # noqa: S104


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1"])
def test_on_device_loopback_may_use_plain_http_cookies(host: str) -> None:
    assert Settings(pharmaos_env="production", api_host=host, cookie_secure=False)


def test_development_is_not_restricted() -> None:
    host = "0.0.0.0"  # noqa: S104
    assert Settings(pharmaos_env="development", api_host=host, cookie_secure=False)
