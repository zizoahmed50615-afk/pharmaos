"""
A KEYRING THAT NEVER ANSWERS MUST NOT BE A BOOT THAT NEVER FINISHES.

`keyring.get_password` is synchronous and has no deadline of its own. Measured 25 Dec 2026 with
a backend that sleeps: the read waited the full duration and returned, so nothing cuts it short,
and a backend that blocks blocks for as long as it likes. Above it the desktop launcher waits 90
seconds for /api/v1/health and then gives up, so a hung keyring reads on screen as "PharmaOS did
not start" with nothing connecting the two.

These tests are about the arithmetic only: the call is bounded, a slow read is bounded, and a
working read is unchanged. What a timed-out read MEANS for trading is a separate decision and is
not asserted here.
"""

from __future__ import annotations

import time

import pytest

from pharmaos_api.security import keystore
from pharmaos_api.security.keystore import KeystoreUnavailableError


def test_a_read_that_never_answers_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    def never(name: str) -> str | None:
        time.sleep(2)
        return "unreachable"

    monkeypatch.setattr(keystore, "_keyring_read", never)
    monkeypatch.setattr(keystore, "_KEYRING_READ_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(keystore, "_KEYRING_READ_ATTEMPTS", 2)

    started = time.monotonic()
    # Development falls back to the dev store after the timeout; the point of this test is the
    # ARITHMETIC, so it asserts the call came back rather than what it came back with.
    keystore.get_secret("SOME_SECRET")
    elapsed = time.monotonic() - started
    assert elapsed < 1.5, f"the read was not bounded: {elapsed:.1f}s"


def test_in_production_a_bounded_read_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Production:
        is_production = True

    monkeypatch.setattr(keystore, "get_settings", lambda: _Production())
    monkeypatch.setattr(keystore, "_keyring_read", lambda name: time.sleep(2) or "unreachable")
    monkeypatch.setattr(keystore, "_KEYRING_READ_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(keystore, "_KEYRING_READ_ATTEMPTS", 2)

    with pytest.raises(KeystoreUnavailableError):
        keystore.get_secret("SOME_SECRET")


def test_a_working_read_is_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(keystore, "_keyring_read", lambda name: "the-value")
    assert keystore.get_secret("SOME_SECRET") == "the-value"


def test_the_launcher_patience_is_the_number_this_module_mirrors() -> None:
    """THE TWO NUMBERS ARE COMPARED IN CODE, NOT IN A COMMENT. The launcher's 90 seconds lives in
    apps/desktop/src/runtime/orchestrator.ts; this module mirrors it so the relationship can be
    asserted. If somebody changes the launcher, this fails rather than drifting quietly."""
    from pathlib import Path

    source = Path(__file__).resolve().parents[2] / "desktop" / "src" / "runtime" / "orchestrator.ts"
    text = source.read_text(encoding="utf-8")
    assert (
        "waitHttp(`http://127.0.0.1:${API_PORT}/api/v1/health`, 90000, 'API')" in text
    ), "the launcher's patience changed; update _BOOT_PATIENCE_SECONDS to match"
    assert keystore._BOOT_PATIENCE_SECONDS == 90.0


def test_the_deadline_is_shorter_than_the_launcher_s_patience() -> None:
    """The launcher gives the API 90 seconds to answer /health, and the bound here has to sit under
    that with room for the rest of the boot - asserted, not trusted to stay small."""
    total = keystore._KEYRING_READ_TIMEOUT_SECONDS * keystore._KEYRING_READ_ATTEMPTS
    assert total < 30, f"a hung keyring can hold the boot for {total:.0f}s against a 90s patience"
