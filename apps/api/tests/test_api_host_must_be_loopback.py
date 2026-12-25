"""
A PRODUCTION API DOES NOT LISTEN OFF LOOPBACK, AND SAYS SO RATHER THAN ACCEPTING IT.

The API used to allow a non-loopback `API_HOST` in production as long as `COOKIE_SECURE` was
also true. That made the guard a convention: the only thing between a pharmacy's API and every
device on its wifi was an operator setting two variables consistently, and a guard that a second
variable can satisfy is the same shape as a licence check a flag can switch off.

The gateway is the one door. It listens on the LAN, serves the gateway certificate, and proxies
to this API on loopback, so a device is authenticated in exactly one place.

The negative half of this rule is the point: the refusal must fire for every way of saying "all
interfaces", not only for the literal string, because a guard that recognises one spelling of a
wildcard is a guard that the next person walks around with the other spelling.
"""

from __future__ import annotations

import pytest

from pharmaos_api.config import ConfigError, Settings


@pytest.mark.parametrize(
    "host", ["0.0.0.0", "::", "[::]", "*", "", "192.168.1.20", "10.0.0.5"]  # noqa: S104
)
def test_production_refuses_a_host_that_is_not_loopback(host: str) -> None:
    with pytest.raises(ConfigError, match="loopback"):
        Settings(pharmaos_env="production", api_host=host, cookie_secure=True)  # noqa: S104


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1", "LOCALHOST"])
def test_production_accepts_loopback_in_any_spelling(host: str) -> None:
    assert Settings(pharmaos_env="production", api_host=host, cookie_secure=True).api_host == host


def test_the_refusal_names_the_gateway_as_the_supported_path() -> None:
    with pytest.raises(ConfigError) as caught:
        Settings(pharmaos_env="production", api_host="0.0.0.0", cookie_secure=True)  # noqa: S104
    message = str(caught.value)
    assert "TILL_GATEWAY_LISTEN" in message and "MOBILE_GATEWAY_LISTEN" in message
    assert "127.0.0.1" in message


def test_development_may_listen_off_loopback() -> None:
    """The sandbox, the rehearsal device and the dev serve need it; none of them is a pharmacy."""
    wildcard = "0.0.0.0"  # noqa: S104
    assert Settings(
        pharmaos_env="development", api_host=wildcard, cookie_secure=False
    ).api_host == (  # noqa: E501
        wildcard
    )
