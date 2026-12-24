"""A configured zone that does not resolve refuses the boot; an empty one does not.

Decided 24 Dec. The distinction is the whole test: a typo in DEVICE_TIMEZONE has no zone it
could have meant, so the device must not start and run every local-day rule on the machine's
clock; an unset DEVICE_TIMEZONE is a setup step on a fresh install, so it trades, keeps the
documented fallback, and says in words that nothing is configured.
"""

import logging

import pytest

from pharmaos_api.config import ConfigError, Settings


def test_a_typo_in_the_zone_refuses_the_boot_and_names_the_value() -> None:
    with pytest.raises(ConfigError) as err:
        Settings(device_timezone="Cairo")

    message = str(err.value)
    assert "'Cairo'" in message, "the value it read is in the message"
    assert "Africa/Cairo" in message, "and a value that would have worked"
    assert "tzdata" in message, "and the package that would have answered"
    assert "silently" in message, "and what the device would otherwise have done"


def test_a_trailing_space_is_a_typo_too() -> None:
    with pytest.raises(ConfigError):
        Settings(device_timezone="Africa/Cairo ")


def test_the_configured_zone_loads() -> None:
    assert Settings(device_timezone="Africa/Cairo").device_timezone == "Africa/Cairo"


def test_an_empty_zone_does_not_refuse_the_boot_and_says_so(caplog) -> None:
    with caplog.at_level(logging.WARNING, logger="pharmaos_api.config"):
        settings = Settings(device_timezone="")

    assert settings.device_timezone == ""
    said = " ".join(record.getMessage() for record in caplog.records)
    assert "DEVICE_TIMEZONE is not set" in said, "the setup step is announced, not silent"
    assert "follows this machine's clock" in said, "and says what happens until it is set"
